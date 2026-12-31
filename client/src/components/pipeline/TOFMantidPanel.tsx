import { FileUp, X } from 'lucide-react'
import { usePipelineContext, type TOFMantid } from '@/contexts/pipeline/PipelineContext'
import { useRootContext } from '@/contexts/RootContext'
import { serverMessage } from '@/lib/protocol'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'

const SELECT = 'h-7 w-36 rounded-sm border border-input bg-background px-2 text-sm'

// Options only Mantid's steps have, for a TOF pipeline with Mantid nodes
export function TOFMantidPanel({ remote, index, integrate }: { remote: boolean; index: boolean; integrate: boolean }) {
  const { tofMantid: m, setTOFMantid: set, tofCorrections, running } = usePipelineContext()
  const { serverWS } = useRootContext()
  const browse = () =>
    serverWS.current?.send(serverMessage('pipeline.browse', {
      field: 'detectorCalibration', title: 'Select the detector calibration (.xml)', directory: false,
    }))
  const number = (key: 'vanadiumRebunch' | 'vanadiumSmoothPoints', label: string, title: string, placeholder: string) => (
    <>
      <span className="font-medium cursor-help" title={title}>{label}</span>
      <Input
        value={m[key]}
        onChange={e => set({ [key]: e.target.value })}
        placeholder={placeholder}
        disabled={running}
        className="h-7 text-sm w-28"
      />
    </>
  )
  return (
    <div className="border border-border rounded-sm px-2 py-1.5 text-sm" data-testid="tof-mantid">
      <div className="font-medium pb-1.5">Mantid</div>
      <div className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 items-center">
        <span
          className="font-medium cursor-help"
          title={'Instrument parameter file (LoadParameterFile) applied to every run, e.g. refined detector positions'
            + (remote ? ' (a path on the processing server)' : '')}
        >
          Detector Calibration
        </span>
        <div className="flex items-center gap-1.5">
          <Input
            value={m.detectorCalibration}
            onChange={e => set({ detectorCalibration: e.target.value })}
            placeholder="None"
            disabled={running}
            className="h-7 text-sm"
            data-testid="tof-detectorCalibration"
          />
          {!remote && (
            <Button
              variant="outline" size="sm" className="h-7 px-2" disabled={running}
              onClick={browse} title="Browse for the detector calibration"
            >
              <FileUp className="w-3.5 h-3.5" />
            </Button>
          )}
          {m.detectorCalibration && (
            <Button
              variant="ghost" size="sm" className="h-7 px-1.5" disabled={running}
              onClick={() => set({ detectorCalibration: '' })} title="Clear"
            >
              <X className="w-3.5 h-3.5" />
            </Button>
          )}
        </div>
        {index && (
          <>
            <span
              className="font-medium cursor-help"
              title="Fit each detector bank's position and rotation to the indexed peaks of the run with most (SCDCalibratePanels; needs the unit cell). Refine and Integrate use it"
            >
              Calibrate Panels
            </span>
            <div className="flex items-center">
              <Switch
                checked={m.calibratePanels}
                onCheckedChange={v => set({ calibratePanels: v })}
                disabled={running}
                data-testid="tof-mantid-calibrate"
              />
            </div>
            <span
              className="font-medium cursor-help"
              title="Each run's orientation is always its own. Together: one cell fitted to all runs' peaks (needs the unit cell)"
            >
              Index Runs
            </span>
            <select
              className={SELECT}
              value={m.indexRuns}
              onChange={e => set({ indexRuns: e.target.value as TOFMantid['indexRuns'] })}
              disabled={running}
              data-testid="tof-mantid-index-runs"
            >
              <option value="each">Each alone</option>
              <option value="global">Together (one cell)</option>
            </select>
          </>
        )}
        {integrate && tofCorrections.incidentSpectrum && (
          <>
            {number('vanadiumRebunch', 'Vanadium Rebunch', 'Rebunch the vanadium and empty runs by this many bins (blank: 7)', '7')}
            {number('vanadiumSmoothPoints', 'Vanadium Smoothing', 'SmoothData points for the vanadium and empty runs (blank: 15)', '15')}
          </>
        )}
      </div>
    </div>
  )
}
