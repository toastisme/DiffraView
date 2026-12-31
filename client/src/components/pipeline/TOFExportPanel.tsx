import { useEffect } from 'react'
import { usePipelineContext, type TOFExport } from '@/contexts/pipeline/PipelineContext'
import { Input } from '@/components/ui/input'

const SELECT = 'h-7 w-36 rounded-sm border border-input bg-background px-2 text-sm'

const DIALS_FORMATS = [['shelx', 'SHELX (.hkl)'], ['mtz', 'MTZ (.mtz)']]
const MANTID_FORMATS = [['shelx', 'SHELX (.hkl)'], ['jana', 'Jana (.int)'], ['gsas', 'GSAS (.hkl)'], ['fullprof', 'Fullprof (.int)']]

// The format and filters of a TOF pipeline's export node: dials.export, or Mantid's SaveReflections
export function TOFExportPanel({ mantid }: { mantid: boolean }) {
  const { tofExport: e, setTOFExport: set, running } = usePipelineContext()
  const formats = mantid ? MANTID_FORMATS : DIALS_FORMATS
  useEffect(() => {
    if (!formats.some(([value]) => value === e.format)) set({ format: 'shelx' })
  }, [mantid, e.format])
  const number = (key: 'minPartiality' | 'minISigma', label: string, title: string, placeholder: string) => (
    <>
      <span className="font-medium cursor-help" title={title}>{label}</span>
      <Input
        value={e[key]}
        onChange={ev => set({ [key]: ev.target.value })}
        placeholder={placeholder}
        disabled={running}
        className="h-7 text-sm w-28"
      />
    </>
  )
  return (
    <div className="border border-border rounded-sm px-2 py-1.5 text-sm" data-testid="tof-export">
      <div className="font-medium pb-1.5">Export</div>
      <div className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 items-center">
        <span
          className="font-medium cursor-help"
          title={mantid ? 'SaveReflections format, written to the export folder' : 'dials.export format: exported.hkl (SHELX HKLF) or exported.mtz'}
        >
          Format
        </span>
        <select
          className={SELECT}
          value={e.format}
          onChange={ev => set({ format: ev.target.value as TOFExport['format'] })}
          disabled={running}
          data-testid="tof-export-format"
        >
          {formats.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        {!mantid && <>
        <span
          className="font-medium cursor-help"
          title="dials.export intensity (Auto: dials.export's choice, e.g. scaled intensities after scaling)"
        >
          Intensity
        </span>
        <select
          className={SELECT}
          value={e.intensity}
          onChange={ev => set({ intensity: ev.target.value as TOFExport['intensity'] })}
          disabled={running}
        >
          <option value="auto">Auto</option>
          <option value="profile">Profile</option>
          <option value="sum">Sum</option>
        </select>
        {number('minPartiality', 'Min Partiality', 'dials.export mtz.partiality_threshold (blank: 0.4)', '0.4')}
        </>}
        {mantid
          ? number('minISigma', 'Min I/σ', 'SaveReflections MinIntensOverSigma (blank: 0)', '0')
          : number('minISigma', 'Min I/σ', 'dials.export mtz.min_isigi (blank: -5)', '-5')}
      </div>
    </div>
  )
}
