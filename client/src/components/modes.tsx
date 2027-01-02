import { ComponentType } from "react"
import { useRootContext } from "@/contexts/RootContext"
import { ModeName, modeName } from "@/lib/modes"
import { PreImportAlgorithmTabs } from "@/components/pre_import/PreImportAlgorithmTabs"
import { PreImportReflectionTableSheet } from "@/components/pre_import/PreImportReflectionTableSheet"
import { ToFLaueAlgorithmTabs } from "@/components/tof_laue/ToFLaueAlgorithmTabs"
import { ToFLaueReflectionTableSheet } from "@/components/tof_laue/ToFLaueReflectionTable"
import { RotationAlgorithmTabs } from "@/components/rotation/RotationAlgorithmTabs"
import { RotationReflectionTableSheet } from "@/components/rotation/RotationReflectionTable"
import { RotationUtilsDialogs, RotationUtilsMenuItems } from "@/components/rotation/RotationUtilsMenu"
import { ToFLaueUtilsMenuItems } from "@/components/tof_laue/ToFLaueUtilsMenu"
import { PipelineAlgorithmTabs } from "@/components/pipeline/PipelineAlgorithmTabs"
import { usePipelineContext } from "@/contexts/pipeline/PipelineContext"

interface ModeComponents {
  AlgorithmTabs: ComponentType;
  ReflectionTableSheet: ComponentType;
  // The mode's own Utils menu entries, and their dialogs
  UtilsMenuItems: ComponentType;
  UtilsDialogs: ComponentType;
}

const Nothing = () => null;

const PRE_IMPORT: ModeComponents = {
  AlgorithmTabs: PreImportAlgorithmTabs,
  ReflectionTableSheet: PreImportReflectionTableSheet,
  UtilsMenuItems: Nothing,
  UtilsDialogs: Nothing,
};

const MODE_COMPONENTS: Record<ModeName, ModeComponents> = {
  tof_laue: {
    AlgorithmTabs: ToFLaueAlgorithmTabs,
    ReflectionTableSheet: ToFLaueReflectionTableSheet,
    UtilsMenuItems: ToFLaueUtilsMenuItems,
    UtilsDialogs: Nothing,
  },
  rotation: {
    AlgorithmTabs: RotationAlgorithmTabs,
    ReflectionTableSheet: RotationReflectionTableSheet,
    UtilsMenuItems: RotationUtilsMenuItems,
    UtilsDialogs: RotationUtilsDialogs,
  },
};

function useModeComponents(): ModeComponents {
  const { capabilities } = useRootContext();
  const { pipeline, dataType } = usePipelineContext();
  const mode = modeName(capabilities.experimentType);
  if (mode !== null) return MODE_COMPONENTS[mode];
  // A pipeline's step tabs before import, for the data it is for
  if (!pipeline) return PRE_IMPORT;
  return { ...PRE_IMPORT, AlgorithmTabs: MODE_COMPONENTS[modeName(dataType)!].AlgorithmTabs };
}

// Both views stay mounted (the step tabs keep the pipeline in sync)
export function AlgorithmTabs() {
  const { AlgorithmTabs } = useModeComponents();
  const { algorithmView } = useRootContext();
  return (
    <>
      <div className="flex-1 min-h-0 flex flex-col" style={{ display: algorithmView === "pipeline" ? "flex" : "none" }}>
        <PipelineAlgorithmTabs/>
      </div>
      <div className="flex-1 min-h-0 flex flex-col" style={{ display: algorithmView === "details" ? "flex" : "none" }}>
        <AlgorithmTabs/>
      </div>
    </>
  );
}

export function ReflectionTableSheet() {
  const { ReflectionTableSheet } = useModeComponents();
  return <ReflectionTableSheet/>;
}

export function UtilsMenuItems() {
  const { UtilsMenuItems } = useModeComponents();
  return <UtilsMenuItems/>;
}

export function UtilsDialogs() {
  const { UtilsDialogs } = useModeComponents();
  return <UtilsDialogs/>;
}
