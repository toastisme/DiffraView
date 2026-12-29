// The processing report's shapes (pipeline/processing_report.py build_report)

// One resolution shell (or the overall figures) of a report's merging stats.
export interface MergingBin {
  dMax: number | null
  dMin: number | null
  nObs: number | null
  nUniq: number | null
  multiplicity: number | null
  completeness: number | null
  iOverSigma: number | null
  rMerge: number | null
  rMeas: number | null
  rPim: number | null
  ccHalf: number | null
  ccHalfSignificant: boolean | null
  // Only with anomalous inputs (processing_report.TABLE1_ANOM_ROWS).
  anomCompleteness?: number | null
  anomMultiplicity?: number | null
  ccAnom?: number | null
  anomSlope?: number | null
}

export interface Table1Merging {
  overall: MergingBin
  low: MergingBin
  high: MergingBin
  anomalous?: boolean
}

// dials.correlation_matrix on cosym's output (multi_crystal._cluster_sweeps);
// positions index labels/names and cc_matrix.
export interface SweepClusters {
  labels: string[]
  names: string[]
  cc_matrix: number[][]
  clusters: { positions: number[]; completeness: number; multiplicity: number }[]
  outliers: number[]
  found: boolean
}

export interface ReportSweep {
  name: string
  dataLocation: string
  outcome: string
  notes: string[]
  imageRange?: [number, number]
  spots?: { total: number; perImage: number[] }
  indexing?: {
    lattice: string
    cell: number[]
    nIndexed?: number
    nSpots?: number
    finalSetting?: boolean
  }
  integration?: {
    status: string
    rmsdLow: number | null
    rmsdHigh: number | null
    mosaicity: number | null
  }
  batches?: [number, number]
  scaled?: boolean
}

// One report
export interface ProcessingReportData {
  title: string
  notes: string[]
  statsNote?: string
  batchNote?: string
  spaceGroup?: string
  unitCell?: { values: number[]; sds: number[] | null; nCrystals: number | null; basis: string } | null
  merging?: Table1Merging & {
    shells: MergingBin[]
    nBins: number
  }
  // One Table 1 per wavelength, when the scaled data has more than one.
  wavelengths?: { wavelength: number; nSweeps: number; merging?: Table1Merging; statsNote?: string }[]
  wavelengthNote?: string
  clusters?: SweepClusters
  batches?: {
    batch: number[]
    rMerge: (number | null)[]
    iOverSigma: (number | null)[]
    scale: (number | null)[] | null
    ranges: { name: string; start: number; end: number }[]
  }
  sweeps: ReportSweep[]
  nScaled: number
  files: { label: string; path: string }[]
}
