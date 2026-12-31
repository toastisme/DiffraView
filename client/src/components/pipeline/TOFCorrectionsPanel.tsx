import { FileUp, X } from 'lucide-react'
import {
  usePipelineContext, type BrowseField, type TOFAbsorption,
} from '@/contexts/pipeline/PipelineContext'
import { useRootContext } from '@/contexts/RootContext'
import { serverMessage } from '@/lib/protocol'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Switch } from '@/components/ui/switch'

const ABSORPTION_FIELDS: [keyof TOFAbsorption, string, string][] = [
  ['radius', 'Radius (mm)', 'sample_radius'],
  ['numberDensity', 'Number Density', 'sample_number_density'],
  ['scatteringXSection', 'Scattering XSection', 'scattering_x_section'],
  ['absorptionXSection', 'Absorption XSection', 'absorption_x_section'],
]

// dials.tof_integrate's corrections for a TOF pipeline's integrate node
export function TOFCorrectionsPanel({ remote, mantid }: { remote: boolean; mantid: boolean }) {
  const { tofCorrections: c, setTOFCorrections: set, running } = usePipelineContext()
  const { serverWS } = useRootContext()
  const browse = (field: BrowseField, title: string) =>
    serverWS.current?.send(serverMessage('pipeline.browse', { field, title, directory: false }))

  const runField = (field: 'incidentRun' | 'emptyRun', label: string, title: string) => (
    <>
      <span className="font-medium cursor-help" title={title}>{label}</span>
      <div className="flex items-center gap-1.5">
        <Input
          value={c[field]}
          onChange={e => set({ [field]: e.target.value })}
          placeholder={field === 'incidentRun' ? 'Required' : 'None'}
          disabled={running}
          className="h-7 text-sm"
          data-testid={`tof-${field}`}
        />
        {!remote && (
          <Button
            variant="outline" size="sm" className="h-7 px-2" disabled={running}
            onClick={() => browse(field, `Select the ${label.toLowerCase()}`)}
            title={`Browse for the ${label.toLowerCase()}`}
          >
            <FileUp className="w-3.5 h-3.5" />
          </Button>
        )}
        {c[field] && (
          <Button
            variant="ghost" size="sm" className="h-7 px-1.5" disabled={running}
            onClick={() => set({ [field]: '' })} title="Clear"
          >
            <X className="w-3.5 h-3.5" />
          </Button>
        )}
      </div>
    </>
  )

  const absorption = (which: 'vanadium' | 'sample', heading: string) => (
    <>
      <span className="col-span-2 text-muted-foreground pt-1">{heading}</span>
      {ABSORPTION_FIELDS.map(([key, label, param]) => (
        <Field key={`${which}-${key}`} label={label} title={`dials.tof_integrate absorption.${which === 'vanadium' ? 'incident' : 'target'}_spectrum.${param}`}>
          <Input
            value={c[which][key]}
            onChange={e => set({ [which]: { ...c[which], [key]: e.target.value } })}
            disabled={running}
            className="h-7 text-sm w-28"
          />
        </Field>
      ))}
    </>
  )

  return (
    <div className="border border-border rounded-sm px-2 py-1.5 text-sm" data-testid="tof-corrections">
      <div className="font-medium pb-1.5">Integration Corrections</div>
      {mantid && (
        <div className="text-muted-foreground pb-1.5" data-testid="tof-corrections-mantid">
          Mantid applies these to each whole run (every pixel and time bin) before integrating.
        </div>
      )}
      <div className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1.5 items-center">
        <Field label="Lorentz" title="dials.tof_integrate corrections.lorentz">
          <Switch checked={c.lorentz} onCheckedChange={v => set({ lorentz: v })} disabled={running} data-testid="tof-lorentz" />
        </Field>
        <Field
          label="Incident Spectrum"
          title="Normalise by a vanadium run (corrections.incident_run), less an empty run if given (corrections.empty_run)"
        >
          <Switch
            checked={c.incidentSpectrum}
            onCheckedChange={v => set(v ? { incidentSpectrum: true } : { incidentSpectrum: false, sphericalAbsorption: false })}
            disabled={running}
            data-testid="tof-incident-spectrum"
          />
        </Field>
        {c.incidentSpectrum && (
          <>
            {runField('incidentRun', 'Vanadium Run', 'corrections.incident_run' + (remote ? ' (a path on the processing server)' : ''))}
            {runField('emptyRun', 'Empty Run', 'corrections.empty_run' + (remote ? ' (a path on the processing server)' : ''))}
            <Field
              label="Spherical Absorption"
              title="Correct the vanadium and sample spectra for absorption by a sphere (corrections.absorption)"
            >
              <Switch
                checked={c.sphericalAbsorption}
                onCheckedChange={v => set({ sphericalAbsorption: v })}
                disabled={running}
              />
            </Field>
            {c.sphericalAbsorption && absorption('vanadium', 'Vanadium')}
            {c.sphericalAbsorption && absorption('sample', 'Sample')}
          </>
        )}
      </div>
    </div>
  )
}

function Field({ label, title, children }: { label: string; title: string; children: React.ReactNode }) {
  return (
    <>
      <span className="font-medium cursor-help" title={title}>{label}</span>
      <div className="flex items-center">{children}</div>
    </>
  )
}
