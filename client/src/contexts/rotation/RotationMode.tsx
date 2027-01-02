import { ReactNode } from 'react';
import { StateTarget } from '@/lib/protocol';
import { RotationFindSpotsProvider, useRotationFindSpotsContext } from './RotationFindSpotsContext';
import { RotationIndexProvider, useRotationIndexContext } from './RotationIndexContext';
import { RotationRefineProvider, useRotationRefineContext } from './RotationRefineContext';
import { RotationIntegrateProvider, useRotationIntegrateContext } from './RotationIntegrateContext';
import { RotationScaleProvider, useRotationScaleContext } from './RotationScaleContext';
import { RotationExportProvider, useRotationExportContext } from './RotationExportContext';
import { RotationSymmetryProvider, useRotationSymmetryContext } from './RotationSymmetryContext';
import { RotationExtraStepProviders, useRotationExtraStepContext } from './RotationExtraStepContexts';
import { EXTRA_STEPS, ExtraStepName } from '@/lib/protocol';

export const RotationProviders = ({ children }: { children: ReactNode }) => (
  <RotationExtraStepProviders>
  <RotationScaleProvider>
  <RotationExportProvider>
  <RotationSymmetryProvider>
    <RotationIntegrateProvider>
      <RotationRefineProvider>
        <RotationIndexProvider>
          <RotationFindSpotsProvider>{children}</RotationFindSpotsProvider>
        </RotationIndexProvider>
      </RotationRefineProvider>
    </RotationIntegrateProvider>
  </RotationSymmetryProvider>
  </RotationExportProvider>
  </RotationScaleProvider>
  </RotationExtraStepProviders>
);

// The state.update targets this mode's contexts handle, and their reset
export const useRotationModeState = () => {
  const findSpots = useRotationFindSpotsContext();
  const index = useRotationIndexContext();
  const refine = useRotationRefineContext();
  const integrate = useRotationIntegrateContext();
  const scale = useRotationScaleContext();
  const exportState = useRotationExportContext();
  const symmetry = useRotationSymmetryContext();
  const extras: Record<ExtraStepName, ReturnType<typeof useRotationExtraStepContext>> = {
    estimate_gain: useRotationExtraStepContext("estimate_gain"),
    detect_blanks: useRotationExtraStepContext("detect_blanks"),
    search_beam_position: useRotationExtraStepContext("search_beam_position"),
    check_indexing_symmetry: useRotationExtraStepContext("check_indexing_symmetry"),
    cluster: useRotationExtraStepContext("cluster"),
    estimate_resolution: useRotationExtraStepContext("estimate_resolution"),
    space_group: useRotationExtraStepContext("space_group"),
    two_theta_refine: useRotationExtraStepContext("two_theta_refine"),
  };
  const updaters: Partial<Record<StateTarget, (params: Record<string, any>) => void>> = {
    find_spots: findSpots.updateParams,
    index: index.updateParams,
    refine: refine.updateParams,
    integrate: integrate.updateParams,
    scale: scale.updateParams,
    symmetry: symmetry.updateParams,
    export_scaled: exportState.updateParams,
    ...Object.fromEntries(EXTRA_STEPS.map((step) => [step, extras[step].updateParams])),
  };
  const reset = () => {
    findSpots.reset();
    index.reset();
    refine.reset();
    integrate.reset();
    scale.reset();
    exportState.reset();
    symmetry.reset();
    EXTRA_STEPS.forEach((step) => extras[step].reset());
  };
  return { updaters, reset };
};
