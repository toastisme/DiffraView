"""
Runs in Mantid's own Python (not DIALS'): one step on one or more ISIS SXD
runs, reading and writing peaks as JSON (diffralib.mantid.driver converts
them to and from DIALS files). Peaks are {i, run, wi, tof, hkl?, intensity?,
sigma?}: run indexes --runs, wi is the workspace index of the pixel's
spectrum and i the peak's place in --peaks-in. Follows the SXD reduction
steps of Mantid's single crystal scripts (README "Mantid").

python mantid_script.py <find_spots|index|refine|integrate|export> --runs JSON
    --params JSON --peaks-out FILE [--peaks-in FILE] [--refined-in JSON]
    [--refined-dir DIR] [--out FILE] [--cell JSON]
"""

import argparse
import json
import os
import sys

from mantid.kernel import V3D, config

config["UpdateInstrumentDefinitions.OnStartup"] = "0"
config["CheckMantidVersion.OnStartup"] = "0"
config["usagereports.enabled"] = "0"

import numpy as np
from mantid.simpleapi import (
    AddPeak,
    CalculateUMatrix,
    ClearInstrumentParameters,
    ClearMaskFlag,
    CloneWorkspace,
    CombinePeaksWorkspaces,
    ConvertToDiffractionMDWorkspace,
    ConvertUnits,
    CreatePeaksWorkspace,
    CropWorkspace,
    DeleteWorkspace,
    Divide,
    FilterPeaks,
    FindSXPeaks,
    FindUBUsingFFT,
    FindUBUsingIndexedPeaks,
    FindUBUsingLatticeParameters,
    IndexPeaks,
    IntegratePeaksMD,
    Load,
    LoadNexus,
    LoadParameterFile,
    MaskBTP,
    MaskDetectors,
    Minus,
    NormaliseByCurrent,
    OptimizeCrystalPlacement,
    PredictPeaks,
    RebinToWorkspace,
    SCDCalibratePanels,
    Rebunch,
    SaveNexus,
    SaveReflections,
    SetSample,
    SetUB,
    SmoothData,
    SphericalAbsorption,
)
from mantid.simpleapi import (
    AnalysisDataService as ADS,
)

BANKS = 11
BANK_STRIDE = 4100  # spectra per SXD bank (4096 pixels + 4 empty)
PIXELS = 4096
CELL = ("a", "b", "c", "alpha", "beta", "gamma")
SPHERE = ("Radius", "NumberDensity", "ScatteringXSection", "AbsorptionXSection")


def load_run(path, name, params):
    Load(Filename=path, OutputWorkspace=name)
    CropWorkspace(
        InputWorkspace=name,
        OutputWorkspace=name,
        XMin=params["TofMin"],
        XMax=params["TofMax"],
    )
    ws = ADS.retrieve(name)
    if ws.getInstrument().getName() != "SXD":
        raise ValueError(f"Only ISIS SXD data, not {ws.getInstrument().getName()}")
    if ws.run().hasProperty("gd_prtn_chrg") and ws.run().getProtonCharge() > 0:
        NormaliseByCurrent(InputWorkspace=name, OutputWorkspace=name)
    if params.get("DetectorCalibration"):
        LoadParameterFile(Workspace=name, Filename=params["DetectorCalibration"])
    return name


def find_spots(run, params):
    ws = ADS.retrieve(run)
    y = ws.extractY()
    peaks = CreatePeaksWorkspace(
        InstrumentWorkspace=ws, NumberOfPeaks=0, OutputWorkspace=f"{run}_peaks"
    )
    for bank in range(1, BANKS + 1):
        ws_bank = CloneWorkspace(InputWorkspace=run, OutputWorkspace="bank")
        if params["MaskEdges"]:
            MaskBTP(Workspace=ws_bank, Pixel="edges")
            MaskBTP(Workspace=ws_bank, Tube="edges")
        others = [b for b in range(1, BANKS + 1) if b != bank]
        MaskDetectors(Workspace=ws_bank, ComponentList=",".join(f"bank{b}" for b in others))
        ClearMaskFlag(Workspace=ws_bank)
        y_bank = y[(bank - 1) * BANK_STRIDE : (bank - 1) * BANK_STRIDE + PIXELS]
        threshold = float(np.mean(y_bank) + params["NStd"] * np.std(y_bank))
        found = FindSXPeaks(
            InputWorkspace=ws_bank,
            PeakFindingStrategy="AllPeaks",
            AbsoluteBackground=threshold,
            ResolutionStrategy="AbsoluteResolution",
            XResolution=params["XResolution"],
            PhiResolution=params["PhiResolution"],
            TwoThetaResolution=params["TwoThetaResolution"],
            OutputWorkspace="bank_peaks",
        )
        peaks = CombinePeaksWorkspaces(
            LHSWorkspace=found, RHSWorkspace=peaks, OutputWorkspace=f"{run}_peaks"
        )
    DeleteWorkspace("bank")
    return peaks


def centroids(run, peaks, half=2, tof_fraction=0.01):
    """
    Background-subtracted centroid of each peak over the pixels within half
    of its pixel on its bank and TOF within tof_fraction of its TOF:
    {wi: (fast, slow, tof, var_fast, var_slow, var_tof)}.
    """
    ws = ADS.retrieve(run)
    to_index = ws.getDetectorIDToWorkspaceIndexMap(True, False)
    x = np.array(ws.readX(0))
    tofs = (x[:-1] + x[1:]) / 2
    out = {}
    for i in range(peaks.getNumberPeaks()):
        p = peaks.getPeak(i)
        wi = int(to_index[p.getDetectorID()])
        bank, k = divmod(wi, BANK_STRIDE)
        fast, slow = divmod(k, 64)
        bins = np.nonzero(np.abs(tofs - p.getTOF()) <= tof_fraction * p.getTOF())[0]
        if not len(bins):
            continue
        fs = [(f, sl) for f in range(fast - half, fast + half + 1)
              for sl in range(slow - half, slow + half + 1) if 0 <= f < 64 and 0 <= sl < 64]
        box = np.array([ws.readY(bank * BANK_STRIDE + f * 64 + sl)[bins] for f, sl in fs])
        weights = np.clip(box - np.median(box), 0, None)
        total = weights.sum()
        if total <= 0:
            continue
        f_idx = np.array([f for f, _ in fs], dtype=float)[:, None]
        s_idx = np.array([sl for _, sl in fs], dtype=float)[:, None]
        t = tofs[bins][None, :]
        n = max(int((weights > 0).sum()), 1)
        values = []
        for coord in (f_idx, s_idx, t):
            mean = float((weights * coord).sum() / total)
            spread = float((weights * (coord - mean) ** 2).sum() / total)
            values.append((mean, spread / n))
        out[wi] = (values[0][0], values[1][0], values[2][0], values[0][1], values[1][1], values[2][1])
    return out


def make_peaks(run, peaks_in, name):
    """A peaks workspace of peaks_in on run's instrument, with their hkl, intensity and sigma."""
    ws = ADS.retrieve(run)
    peaks = CreatePeaksWorkspace(InstrumentWorkspace=ws, NumberOfPeaks=0, OutputWorkspace=name)
    for p in peaks_in:
        det = next(iter(ws.getSpectrum(int(p["wi"])).getDetectorIDs()))
        AddPeak(PeaksWorkspace=name, RunWorkspace=run, TOF=p["tof"], DetectorID=det)
        peak = peaks.getPeak(peaks.getNumberPeaks() - 1)
        if p.get("hkl"):
            peak.setHKL(*p["hkl"])
            peak.setIntHKL(V3D(*p["hkl"]))
        if "intensity" in p:
            peak.setIntensity(p["intensity"])
            peak.setSigmaIntensity(p.get("sigma") or 0.0)
            peak.setRunNumber(int(p["run"]) + 1)
    return peaks


def _cell(params):
    cell = [params.get(k) for k in CELL]
    if any(v is not None for v in cell) and not all(v is not None for v in cell):
        raise ValueError("Give all of a, b, c, alpha, beta and gamma, or none")
    return dict(zip(CELL, cell)) if cell[0] is not None else None


def index(runs, peaks_by_run, params, calibration_out=None):
    """Each run's peaks indexed: one B for all (GlobalB, with a known cell) or each alone."""
    cell = _cell(params)
    global_b = params["GlobalB"] and len(runs) > 1
    if global_b and cell is None:
        raise ValueError("Indexing runs together (GlobalB) needs the unit cell")
    if calibration_out:
        if cell is None:
            raise ValueError("Calibrating the panels needs the unit cell")
        calibrate_panels(runs, peaks_by_run, params, cell, calibration_out)
    tables = [make_peaks(run, peaks_by_run[i], f"{run}_indexed") for i, run in enumerate(runs)]
    for table in tables:
        if cell:
            FindUBUsingLatticeParameters(PeaksWorkspace=table, Tolerance=params["Tolerance"], **cell)
        else:
            FindUBUsingFFT(
                PeaksWorkspace=table,
                MinD=params["MinD"],
                MaxD=params["MaxD"],
                Tolerance=params["Tolerance"],
            )
    if global_b:
        _global_b(tables, cell, params["Tolerance"])
    for table in tables:
        IndexPeaks(PeaksWorkspace=table, Tolerance=params["Tolerance"], RoundHKLs=True)
    return tables


def calibrate_panels(runs, peaks_by_run, params, cell, out):
    """Each bank's position and rotation from the run with most indexed peaks, then on every run."""
    best, best_n = None, -1
    for i, run in enumerate(runs):
        table = make_peaks(run, peaks_by_run[i], f"{run}_calibration")
        FindUBUsingLatticeParameters(PeaksWorkspace=table, Tolerance=params["Tolerance"], **cell)
        IndexPeaks(PeaksWorkspace=table, Tolerance=params["Tolerance"], RoundHKLs=True)
        CalculateUMatrix(PeaksWorkspace=table, **cell)
        n = IndexPeaks(PeaksWorkspace=table, Tolerance=0.25, RoundHKLs=True)[0]
        if n > best_n:
            best, best_n = table, n
    print(f"Calibrating panels on {best_n} peaks of {best.name()}")
    stem = os.path.splitext(out)[0]
    SCDCalibratePanels(
        PeakWorkspace=best,
        OutputWorkspace="calibration",
        RecalculateUB=False,
        CalibrateL1=False,
        CalibrateBanks=True,
        TuneSamplePosition=False,
        SearchRadiusTransBank=0.1,
        SearchradiusRotXBank=5,
        SearchradiusRotYBank=5,
        SearchradiusRotZBank=5,
        XmlFilename=out,
        CSVFilename=stem + ".csv",
        DetCalFilename=stem + ".detcal",
    )
    for run in runs:
        ClearInstrumentParameters(Workspace=run)
        LoadParameterFile(Workspace=run, Filename=out)


def _global_b(tables, cell, tolerance):
    """One cell for all runs, each keeping its own U (the files have no goniometer angles)."""
    from scipy.optimize import least_squares

    indexed = []
    for table in tables:
        IndexPeaks(PeaksWorkspace=table, Tolerance=tolerance, RoundHKLs=True)
        rows = [i for i in range(table.getNumberPeaks()) if table.getPeak(i).getHKL().norm2() > 1e-6]
        hkl = np.array([list(table.getPeak(i).getIntHKL()) for i in rows])
        q = np.array([list(table.getPeak(i).getQSampleFrame()) for i in rows])
        indexed.append((table, hkl, q))

    def residuals(x):
        out = []
        for table, hkl, q in indexed:
            CalculateUMatrix(PeaksWorkspace=table, **dict(zip(CELL, x)))
            ub = 2 * np.pi * table.sample().getOrientedLattice().getUB()
            out.append((hkl @ ub.T - q).ravel())
        return np.concatenate(out)

    x0 = [cell[k] for k in CELL]
    fit = least_squares(residuals, x0)
    residuals(fit.x)
    print("Cell for all runs: " + " ".join(f"{v:.4f}" for v in fit.x))


def refine(runs, peaks_by_run, params, out_dir):
    """Sample position and goniometer tilt of each run (OptimizeCrystalPlacement), saved for integrate."""
    tables = []
    for i, run in enumerate(runs):
        table = make_peaks(run, peaks_by_run[i], f"{run}_refined")
        FindUBUsingIndexedPeaks(PeaksWorkspace=table, Tolerance=params["Tolerance"])
        IndexPeaks(PeaksWorkspace=table, Tolerance=params["Tolerance"], RoundHKLs=True)
        OptimizeCrystalPlacement(
            PeaksWorkspace=table,
            ModifiedPeaksWorkspace=table,
            FitInfoTable=f"{run}_fit",
            AdjustSampleOffsets=params["AdjustSampleOffsets"],
            OptimizeGoniometerTilt=params["OptimizeGoniometerTilt"],
            MaxSamplePositionChangeMeters=params["MaxSamplePositionChangeMeters"],
            MaxIndexingError=params["Tolerance"],
        )
        table = ADS.retrieve(table.name())
        IndexPeaks(PeaksWorkspace=table, Tolerance=params["Tolerance"], RoundHKLs=True)
        fit = ADS.retrieve(f"{run}_fit")
        print(f"Run {i}: " + ", ".join(
            f"{fit.cell(r, 0)} {fit.cell(r, 1):.4g}" for r in range(fit.rowCount())
        ))
        SaveNexus(InputWorkspace=table, Filename=os.path.join(out_dir, f"refined_{i}.nxs"))
        tables.append(table)
    return tables


def _normalise_by_bin_width(name):
    ws = ConvertUnits(InputWorkspace=name, OutputWorkspace=name, Target="Momentum")
    si = ws.spectrumInfo()
    for i in range(ws.getNumberHistograms()):
        if si.hasDetectors(i) and not si.isMonitor(i):
            dx = np.diff(ws.readX(i))
            ws.setY(i, ws.readY(i) / dx)
            ws.setE(i, ws.readE(i) / dx)


def _rebin_and(op, lhs, rhs):
    """lhs op rhs, with a copy of rhs rebinned to lhs (rhs is kept for the next run)."""
    RebinToWorkspace(
        WorkspaceToRebin=rhs, WorkspaceToMatch=lhs, OutputWorkspace="rebinned", PreserveEvents=False
    )
    op(LHSWorkspace=lhs, RHSWorkspace="rebinned", OutputWorkspace=lhs)
    DeleteWorkspace("rebinned")


def _sphere(params, who):
    """SetSample's sphere and material from {who}Radius, ... (mm, atoms/Å³, barn), or None."""
    values = [params.get(who + k) for k in SPHERE]
    if any(v is None for v in values):
        return None
    radius, density, scattering, absorption = values
    shape = (
        f'<sphere id="sphere"><centre x="0" y="0" z="0"/>'
        f'<radius val="{radius / 1000}"/></sphere>'
    )
    material = {
        "SampleNumberDensity": density,
        "CoherentXSection": scattering,
        "IncoherentXSection": 0.0,
        "ScatteringXSection": scattering,
        "AttenuationXSection": absorption,
    }
    return {"Geometry": {"Shape": "CSG", "Value": shape}, "Material": material}


def _absorb(name, sample):
    """name divided by its transmission through sample (SphericalAbsorption)."""
    SetSample(name, **sample)
    SphericalAbsorption(InputWorkspace=name, OutputWorkspace="transmission")
    Divide(LHSWorkspace=name, RHSWorkspace="transmission", OutputWorkspace=name)
    DeleteWorkspace("transmission")


def prepare_corrections(params):
    """The empty run and the vanadium (less the empty run, absorption corrected), in wavelength."""
    loaded = {}
    for path, name in ((params.get("EmptyRun"), "empty"), (params.get("VanadiumRun"), "vanadium")):
        if not path:
            continue
        load_run(path, name, params)
        ConvertUnits(InputWorkspace=name, OutputWorkspace=name, Target="Wavelength")
        Rebunch(InputWorkspace=name, OutputWorkspace=name, NBunch=params["VanadiumRebunch"])
        SmoothData(InputWorkspace=name, OutputWorkspace=name, NPoints=params["VanadiumSmoothPoints"])
        loaded[name] = name
    vanadium, empty = loaded.get("vanadium"), loaded.get("empty")
    if vanadium:
        if empty:
            _rebin_and(Minus, vanadium, empty)
        sphere = _sphere(params, "Vanadium")
        if sphere:
            _absorb(vanadium, sphere)
    print("Corrections: " + ", ".join(
        [*(["empty subtracted"] if empty else []),
         *(["vanadium normalised"] if vanadium else []),
         *(["vanadium absorption"] if vanadium and _sphere(params, "Vanadium") else []),
         *(["sample absorption"] if _sphere(params, "Sample") else []),
         *(["Lorentz"] if params["LorentzCorrection"] else [])]
    ) or "none")
    return empty, vanadium


def correct(run, empty, vanadium, params):
    """The run, empty subtracted, vanadium divided and absorption corrected over the whole workspace."""
    ConvertUnits(InputWorkspace=run, OutputWorkspace=run, Target="Wavelength")
    if empty:
        _rebin_and(Minus, run, empty)
    if vanadium:
        _rebin_and(Divide, run, vanadium)
    sphere = _sphere(params, "Sample")
    if sphere:
        _absorb(run, sphere)


def integrate(runs, peaks_by_run, params, refined):
    empty, vanadium = prepare_corrections(params)
    out = []
    for i, run in enumerate(runs):
        if refined:
            indexed = LoadNexus(Filename=refined[i], OutputWorkspace=f"{run}_indexed")
            IndexPeaks(PeaksWorkspace=indexed, Tolerance=params["Tolerance"], RoundHKLs=True)
            FilterPeaks(
                InputWorkspace=indexed,
                OutputWorkspace=indexed,
                FilterVariable="h^2+k^2+l^2",
                FilterValue=0,
                Operator=">",
            )
            indexed = ADS.retrieve(f"{run}_indexed")
        else:
            peaks_in = [p for p in peaks_by_run[i] if any(p.get("hkl") or ())]
            indexed = make_peaks(run, peaks_in, f"{run}_indexed")
            FindUBUsingIndexedPeaks(PeaksWorkspace=indexed, Tolerance=params["Tolerance"])
        if params["PeakSource"] == "Predicted":
            peaks = PredictPeaks(
                InputWorkspace=indexed,
                OutputWorkspace=f"{run}_predicted",
                WavelengthMin=params["WavelengthMin"],
                WavelengthMax=params["WavelengthMax"],
                MinDSpacing=params["MinDSpacing"],
                MaxDSpacing=params["MaxDSpacing"],
                ReflectionCondition=params["ReflectionCondition"],
            )
        else:
            peaks = indexed
        correct(run, empty, vanadium, params)
        _normalise_by_bin_width(run)
        ConvertToDiffractionMDWorkspace(
            InputWorkspace=run,
            OutputWorkspace="md",
            LorentzCorrection=params["LorentzCorrection"],
            OneEventPerBin=False,
        )
        integrated = IntegratePeaksMD(
            InputWorkspace="md",
            PeaksWorkspace=peaks,
            OutputWorkspace=f"{run}_integrated",
            PeakRadius=params["PeakRadius"],
            BackgroundInnerRadius=params["BackgroundInnerRadius"],
            BackgroundOuterRadius=params["BackgroundOuterRadius"],
            Ellipsoid=params["Ellipsoid"],
            FixQAxis=params["FixQAxis"],
            FixMajorAxisLength=params["FixMajorAxisLength"],
            UseCentroid=params["UseCentroid"],
            MaskEdgeTubes=True,
            IntegrateIfOnEdge=False,
            UseOnePercentBackgroundCorrection=False,
        )
        print(f"Run {i}: integrated {integrated.getNumberPeaks()} peaks")
        out.append(integrated)
        DeleteWorkspace("md")
    return out


def export(runs, peaks_in, params, out_file, cell):
    """peaks_in (with hkl, intensity, sigma; run numbers as batches) in a SaveReflections format."""
    table = make_peaks(runs[0], peaks_in, "export")
    if cell:
        SetUB(Workspace=table, **dict(zip(CELL, cell)))
    SaveReflections(
        InputWorkspace=table,
        Filename=out_file,
        Format=params["Format"],
        MinIntensOverSigma=params["MinIntensOverSigma"],
        SeparateBatchNumbers=len({p["run"] for p in peaks_in}) > 1,
    )
    print(f"Saved {table.getNumberPeaks()} reflections to {os.path.basename(out_file)}")


def peaks_json(run_index, run, peaks, centred=None):
    """Peaks as dicts; centred ({wi: centroid}) adds x, y (pixel index units) and variances."""
    ws = ADS.retrieve(run)
    to_index = ws.getDetectorIDToWorkspaceIndexMap(True, False)
    out = []
    for i in range(peaks.getNumberPeaks()):
        p = peaks.getPeak(i)
        if p.getDetectorID() not in to_index:
            continue
        wi = int(to_index[p.getDetectorID()])
        peak = {
            "run": run_index,
            "wi": wi,
            "tof": p.getTOF(),
            "hkl": [float(v) for v in p.getHKL()],
            "intensity": p.getIntensity(),
            "sigma": p.getSigmaIntensity(),
        }
        if centred and wi in centred:
            fast, slow, tof, var_fast, var_slow, var_tof = centred[wi]
            peak.update(fast=fast, slow=slow, tof=tof, variance=[var_fast, var_slow, var_tof])
        out.append(peak)
    return out


def unique(peaks):
    """Peaks found twice (same pixel and TOF) once."""
    seen, out = set(), []
    for p in peaks:
        key = (p["run"], p["wi"], round(p["tof"]))
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def lattice(peaks):
    if not peaks.sample().hasOrientedLattice():
        return None
    lat = peaks.sample().getOrientedLattice()
    return {
        "ub": np.array(lat.getUB()).tolist(),
        "cell": [lat.a(), lat.b(), lat.c(), lat.alpha(), lat.beta(), lat.gamma()],
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=["find_spots", "index", "refine", "integrate", "export"])
    parser.add_argument("--runs", required=True)
    parser.add_argument("--params", default="{}")
    parser.add_argument("--peaks-in")
    parser.add_argument("--peaks-out", required=True)
    parser.add_argument("--refined-in")
    parser.add_argument("--refined-dir")
    parser.add_argument("--out")
    parser.add_argument("--cell")
    parser.add_argument("--calibration-out")
    args = parser.parse_args(argv)
    params = json.loads(args.params)
    paths = json.loads(args.runs)
    peaks_in = []
    if args.peaks_in:
        with open(args.peaks_in) as f:
            peaks_in = json.load(f)
    if args.kind == "export":
        export([load_run(paths[0], "run0", params)], peaks_in, params, args.out,
               json.loads(args.cell) if args.cell else None)
        with open(args.peaks_out, "w") as f:
            json.dump({"peaks": [], "runs": []}, f)
        return 0
    runs = [load_run(path, f"run{i}", params) for i, path in enumerate(paths)]
    by_run = [[p for p in peaks_in if p.get("run", 0) == i] for i in range(len(runs))]
    refined = json.loads(args.refined_in) if args.refined_in else None
    if args.kind == "find_spots":
        tables = [find_spots(run, params) for run in runs]
    elif args.kind == "index":
        tables = index(runs, by_run, params, args.calibration_out)
    elif args.kind == "refine":
        tables = refine(runs, by_run, params, args.refined_dir)
    else:
        tables = integrate(runs, by_run, params, refined)
    out = {"peaks": [], "runs": []}
    for i, (run, table) in enumerate(zip(runs, tables)):
        centred = centroids(run, table) if args.kind == "find_spots" else None
        peaks = peaks_json(i, run, table, centred)
        if args.kind == "find_spots":
            peaks = unique(peaks)
        elif args.kind in ("index", "refine"):
            # In the order given, so the driver matches them to its spots
            if len(peaks) != len(by_run[i]):
                raise ValueError(f"Run {i}: {len(peaks)} peaks back for {len(by_run[i])} given")
            for p, given in zip(peaks, by_run[i]):
                p["i"] = given["i"]
        out["peaks"] += peaks
        out["runs"].append(lattice(table))
    with open(args.peaks_out, "w") as f:
        json.dump(out, f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
