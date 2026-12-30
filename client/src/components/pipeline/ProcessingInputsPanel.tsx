import { useState } from 'react'
import { ChevronDown, FileUp, X } from 'lucide-react'
import { usePipelineContext, type ProcessingInputs } from '@/contexts/pipeline/PipelineContext'
import { useRootContext } from '@/contexts/RootContext'
import { serverMessage } from '@/lib/protocol'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'

// xia2's user inputs for a pipeline run (pipeline/processing_inputs.py),
// checked by the server before anything runs. The space group and unit cell
// are also the Index tab's.
export function ProcessingInputsPanel({
  hasIndexing,
  hasScaling,
  resolutionCutoff,
  determineSymmetry,
  remote,
  tof,
}: {
  hasIndexing: boolean
  hasScaling: boolean
  resolutionCutoff: boolean
  determineSymmetry: boolean
  remote: boolean
  tof: boolean
}) {
  const { processingInputs: inputs, setProcessingInputs, running: sessionLocked } = usePipelineContext()
  const { serverWS } = useRootContext()
  const browseFile = (field: string, title: string) =>
    serverWS.current?.send(serverMessage('pipeline.browse', { field, title }))
  const [open, setOpen] = useState(false)
  if (!hasIndexing && !hasScaling) return null

  const set = (patch: Partial<ProcessingInputs>) => setProcessingInputs(patch)
  const nSet = [
    inputs.spaceGroup,
    inputs.unitCell,
    inputs.dMin,
    inputs.dMax,
    ...(tof ? [] : [inputs.misigma, inputs.absorptionLevel, inputs.reference]),
  ].filter(v => v.trim()).length +
    (inputs.anomalous ? 1 : 0) +
    (tof ? 0 : (inputs.ccHalf.trim() && inputs.ccHalf.trim() !== '0.3' ? 1 : 0) +
      (inputs.twoThetaRefine ? 0 : 1) +
      (inputs.clusterSweeps ? 1 : 0))

  return (
    <div className="border border-border rounded-sm">
      <button
        type="button"
        className="w-full flex items-center gap-2 px-2 py-1.5 text-xs font-medium hover:bg-muted/50"
        onClick={() => setOpen(o => !o)}
        title={tof
          ? 'What is known about the data: symmetry, anomalous, resolution'
          : 'What xia2 lets you say about the data: known symmetry, anomalous, resolution, absorption, a reference'}
      >
        <ChevronDown className={`w-3.5 h-3.5 transition-transform ${open ? '' : '-rotate-90'}`} />
        {tof ? 'Input Parameters' : 'xia2 Input Parameters'}
        <span className="text-muted-foreground font-normal">
          {nSet ? `(${nSet} set)` : tof ? '(defaults)' : '(xia2 defaults)'}
        </span>
      </button>
      {open && (
        <div className="px-2 pb-2 pt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 items-center text-xs">
          {hasIndexing && (
            <>
              <Field
                label="Space Group"
                title={
                  'xia2 space_group=. Index with this symmetry (dials.index known_symmetry.space_group), ' +
                  'use its Laue group in dials.cosym/dials.symmetry instead of choosing one, and put the ' +
                  'scaled data in it instead of deciding the space group from systematic absences. ' +
                  'Blank: determined from the data.'
                }
              >
                <Input
                  value={inputs.spaceGroup}
                  onChange={e => set({ spaceGroup: e.target.value })}
                  placeholder="e.g. P 21 21 21"
                  disabled={sessionLocked}
                  className="h-7 text-xs"
                />
              </Field>
              <Field
                label="Unit Cell"
                title={
                  'xia2 unit_cell= (a b c α β γ, Å and degrees). Index against this cell ' +
                  '(dials.index known_symmetry.unit_cell). Needs a space group, as in xia2.'
                }
              >
                <Input
                  value={inputs.unitCell}
                  onChange={e => set({ unitCell: e.target.value })}
                  placeholder="a b c alpha beta gamma"
                  disabled={sessionLocked}
                  className="h-7 text-xs"
                />
              </Field>
            </>
          )}
          {hasScaling && (
            <>
              <Field
                label="Anomalous"
                title={
                  'xia2 atom= / anomalous=True. Keep Friedel pairs separate in dials.scale ' +
                  '(anomalous=True) and add the anomalous rows (completeness, multiplicity, ' +
                  'correlation, slope) to the report\'s Table 1.'
                }
              >
                <Switch
                  checked={inputs.anomalous}
                  onCheckedChange={v => set({ anomalous: v })}
                  disabled={sessionLocked}
                />
              </Field>
              <Field
                label="Resolution Limits (Å)"
                title={
                  'xia2 d_min= / d_max=. dials.scale cut_data.d_min/d_max. A high-resolution limit ' +
                  'replaces the automatic cutoff, as in xia2. Blank: all the data (and the automatic ' +
                  'cutoff, if on).'
                }
              >
                <div className="flex items-center gap-1.5">
                  <Input
                    value={inputs.dMax}
                    onChange={e => set({ dMax: e.target.value })}
                    placeholder="low (d_max)"
                    disabled={sessionLocked}
                    className="h-7 text-xs w-24"
                  />
                  <span className="text-muted-foreground">to</span>
                  <Input
                    value={inputs.dMin}
                    onChange={e => set({ dMin: e.target.value })}
                    placeholder="high (d_min)"
                    disabled={sessionLocked}
                    className="h-7 text-xs w-24"
                  />
                </div>
              </Field>
              {!tof && resolutionCutoff && !inputs.dMin.trim() && (
                <Field
                  label="Cutoff Criteria"
                  title={
                    'xia2 resolution.cc_half= / resolution.misigma=, used by dials.estimate_resolution ' +
                    'for the automatic cutoff. With both, the more conservative (lower-resolution) ' +
                    'limit wins. xia2\'s default: CC½ = 0.3, no Mn(I/σ) criterion.'
                  }
                >
                  <div className="flex items-center gap-1.5">
                    <span className="text-muted-foreground">CC½</span>
                    <Input
                      value={inputs.ccHalf}
                      onChange={e => set({ ccHalf: e.target.value })}
                      placeholder="0.3"
                      disabled={sessionLocked}
                      className="h-7 text-xs w-16"
                    />
                    <span className="text-muted-foreground">Mn(I/σ)</span>
                    <Input
                      value={inputs.misigma}
                      onChange={e => set({ misigma: e.target.value })}
                      placeholder="off"
                      disabled={sessionLocked}
                      className="h-7 text-xs w-16"
                    />
                  </div>
                </Field>
              )}
              {!tof && (<>
              <Field
                label="Absorption Level"
                title={
                  'dials.scale physical.absorption_level: how strong an absorption surface to fit. ' +
                  'Auto: dials.scale\'s default. Medium or high for strongly absorbing crystals or ' +
                  'long wavelengths.'
                }
              >
                <select
                  className="h-7 w-32 rounded-sm border border-input bg-background px-2 text-xs"
                  value={inputs.absorptionLevel}
                  onChange={e => set({ absorptionLevel: e.target.value })}
                  disabled={sessionLocked}
                >
                  <option value="">Auto</option>
                  <option value="low">Low</option>
                  <option value="medium">Medium</option>
                  <option value="high">High</option>
                </select>
              </Field>
              <Field
                label="Reference"
                title={
                  'xia2 scale.reference_reflection_file=: an MTZ, a DIALS .refl/.expt pair\'s .refl or a ' +
                  'model (.pdb/.cif). dials.cosym indexes every sweep consistently with it and ' +
                  'dials.scale scales against it.' +
                  (remote ? ' A path on the processing server.' : '')
                }
              >
                <div className="flex items-center gap-1.5">
                  <Input
                    value={inputs.reference}
                    onChange={e => set({ reference: e.target.value })}
                    placeholder="none"
                    disabled={sessionLocked}
                    className="h-7 text-xs"
                  />
                  {!remote && (
                    <Button
                      variant="outline"
                      size="sm"
                      className="h-7 px-2"
                      onClick={() => browseFile('reference', 'Select a reference reflection file or model')}
                      disabled={sessionLocked}
                      title="Browse for a reference file"
                    >
                      <FileUp className="w-3.5 h-3.5" />
                    </Button>
                  )}
                  {inputs.reference && (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-7 px-1.5"
                      onClick={() => set({ reference: '' })}
                      disabled={sessionLocked}
                      title="No reference"
                    >
                      <X className="w-3.5 h-3.5" />
                    </Button>
                  )}
                </div>
              </Field>
              <Field
                label="Refine Final Cell"
                title={
                  'xia2 scale.two_theta_refine (on by default): refine one cell from all the scaled ' +
                  'sweeps\' reflection positions (dials.two_theta_refine) and report it with its ' +
                  'esds, writing a .cif and .p4p beside the scaled data.'
                }
              >
                <Switch
                  checked={inputs.twoThetaRefine}
                  onCheckedChange={v => set({ twoThetaRefine: v })}
                  disabled={sessionLocked}
                />
              </Field>
              {determineSymmetry && (
                <Field
                  label="Cluster Sweeps"
                  title={
                    'Like xia2.multiplex: after dials.cosym, compare every pair of sweeps\' intensities ' +
                    '(dials.correlation_matrix) and report the clusters and outliers it finds, with ' +
                    'the CC matrix in the report. Report only; every sweep is still scaled. Needs ' +
                    '3 or more sweeps in a folder.'
                  }
                >
                  <Switch
                    checked={inputs.clusterSweeps}
                    onCheckedChange={v => set({ clusterSweeps: v })}
                    disabled={sessionLocked}
                  />
                </Field>
              )}
              </>)}
            </>
          )}
        </div>
      )}
    </div>
  )
}

function Field({
  label,
  title,
  children,
}: {
  label: string
  title: string
  children: React.ReactNode
}) {
  return (
    <>
      <span className="font-medium cursor-help" title={title}>
        {label}
      </span>
      <div className="flex items-center">{children}</div>
    </>
  )
}
