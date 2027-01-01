import { MenubarItem } from "@/components/ui/menubar"
import { useRootContext } from "@/contexts/RootContext"
import { useExperimentPlannerContext } from "@/contexts/ExperimentPlannerContext"
import { useIntegrationProfilerContext } from "@/contexts/IntegrationProfilerContext"
import { OPTIONAL_VIEWERS } from "@/components/viewers/registry"

// TOF/Laue entries in the Utils menu: viewers shown as tabs once opened
export function ToFLaueUtilsMenuItems() {
  const { capabilities, openViewer } = useRootContext();
  const planner = useExperimentPlannerContext();
  const profiler = useIntegrationProfilerContext();
  const enabled: Record<string, boolean> = {
    experiment_planner: planner.enabled,
    integration_profiler: profiler.enabled,
  };
  return (
    <>
      {OPTIONAL_VIEWERS.filter(({ id }) => capabilities.viewers.includes(id)).map(({ id, label }) => (
        <MenubarItem key={id} disabled={!enabled[id]} onClick={() => openViewer(id)} data-testid={`open-${id}`}>
          {label}
        </MenubarItem>
      ))}
    </>
  );
}
