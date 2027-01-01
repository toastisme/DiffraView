import { ReactNode } from 'react';
import { StateTarget } from '@/lib/protocol';
import { RotationFindSpotsProvider, useRotationFindSpotsContext } from './RotationFindSpotsContext';
import { RotationIndexProvider, useRotationIndexContext } from './RotationIndexContext';
import { RotationRefineProvider, useRotationRefineContext } from './RotationRefineContext';
import { RotationIntegrateProvider, useRotationIntegrateContext } from './RotationIntegrateContext';
import { RotationScaleProvider, useRotationScaleContext } from './RotationScaleContext';
import { RotationExportProvider, useRotationExportContext } from './RotationExportContext';
import { RotationSymmetryProvider, useRotationSymmetryContext } from './RotationSymmetryContext';
import { RotationBeamPositionProvider, useRotationBeamPositionContext } from './RotationBeamPositionContext';
import { RotationTwoThetaRefineProvider, useRotationTwoThetaRefineContext } from './RotationTwoThetaRefineContext';

export const RotationProviders = ({ children }: { children: ReactNode }) => (
  <RotationTwoThetaRefineProvider>
  <RotationBeamPositionProvider>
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
  </RotationBeamPositionProvider>
  </RotationTwoThetaRefineProvider>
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
  const beamPosition = useRotationBeamPositionContext();
  const twoThetaRefine = useRotationTwoThetaRefineContext();
  const updaters: Partial<Record<StateTarget, (params: Record<string, any>) => void>> = {
    find_spots: findSpots.updateParams,
    index: index.updateParams,
    refine: refine.updateParams,
    integrate: integrate.updateParams,
    scale: scale.updateParams,
    symmetry: symmetry.updateParams,
    export_scaled: exportState.updateParams,
    beam_position: beamPosition.updateParams,
    two_theta_refine: twoThetaRefine.updateParams,
  };
  const reset = () => {
    findSpots.reset();
    index.reset();
    refine.reset();
    integrate.reset();
    scale.reset();
    exportState.reset();
    symmetry.reset();
    beamPosition.reset();
    twoThetaRefine.reset();
  };
  return { updaters, reset };
};
