import { Button } from "@/components/ui/button"
import { Slider } from "@/components/ui/slider"
import { NeedsData } from "@/components/ui/NeedsData"
import { usePipelineContext } from "@/contexts/pipeline/PipelineContext"
import { useToFLaueFindSpotsContext } from "@/contexts/tof_laue/ToFLaueFindSpotsContext"

// TOF data: the times of flight a run uses (spot finding, or every Mantid
// step), within the open dataset's
export function TOFRangePanel({ mantid }: { mantid: boolean }) {
  const { tofRange, setTOFRange, running } = usePipelineContext()
  const { minTOF, maxTOF, stepTOF } = useToFLaueFindSpotsContext()
  const known = maxTOF > minTOF
  const value: [number, number] = tofRange ?? [minTOF, maxTOF]
  const round = (v: number) => Math.round(v * 10) / 10
  return (
    <div className="flex flex-col gap-1.5 text-sm">
      <span
        className="font-medium cursor-help"
        title={mantid
          ? "Times of flight every Mantid step uses (TofMin, TofMax)"
          : "Times of flight spot finding uses (dials.find_spots scan_range, for each dataset's images)"}
      >
        TOF Range
      </span>
      <NeedsData className="flex items-center gap-3">
        <span className="w-44 shrink-0 tabular-nums" data-testid="tof-range-value">
          {known ? `${round(value[0])} – ${round(value[1])} µs` : "All"}
        </span>
        <Slider
          className="flex-1"
          min={minTOF}
          max={known ? maxTOF : 1}
          step={stepTOF > 0 ? stepTOF : 1}
          value={known ? value : [0, 1]}
          disabled={running || !known}
          onValueChange={(v) => setTOFRange([v[0], v[1]])}
          data-testid="tof-range"
        />
        <Button
          variant="ghost" size="sm" className="h-7 px-2"
          disabled={running || tofRange === null}
          onClick={() => setTOFRange(null)}
          title="Use every time of flight"
        >
          All
        </Button>
      </NeedsData>
    </div>
  )
}
