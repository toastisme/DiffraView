import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { useRootContext } from "@/contexts/RootContext"
import { StepName } from "@/lib/protocol"

// The backend chosen for step, and the args to run it with if it has its own
// form (BackendParams) rather than the tab's DIALS controls
export function useStepBackend(step: StepName) {
  const { backendFor, backendArgs, capabilities } = useRootContext();
  const backend = backendFor(step);
  const ownForm = backend !== "DIALS" && capabilities.backendParams[backend]?.[step] !== undefined;
  const args = Object.fromEntries(
    Object.entries(backendArgs[step] ?? {}).filter(([, value]) => value.trim() !== "")
  );
  return { backend, ownForm, args };
}

// A non-DIALS backend's parameters for step, as keyword fields (empty: its default)
export function BackendParams({ step }: { step: StepName }) {
  const { backendFor, backendArgs, setBackendArg, capabilities } = useRootContext();
  const backend = backendFor(step);
  const definitions = capabilities.backendParams[backend]?.[step] ?? [];
  const values = backendArgs[step] ?? {};
  return (
    <div className="space-y-2">
      <p className="text-sm text-muted-foreground">{backend} parameters (empty fields use {backend}'s defaults)</p>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-x-6 gap-y-2">
        {definitions.map(({ path, help }) => (
          <div key={path} className="flex items-center gap-2" title={help}>
            <Label htmlFor={`${step}-${path}`} className="w-72 shrink-0 text-xs font-mono">{path}</Label>
            <Input
              id={`${step}-${path}`}
              value={values[path] ?? ""}
              placeholder={help}
              onChange={(e) => setBackendArg(step, path, e.target.value)}
            />
          </div>
        ))}
      </div>
    </div>
  );
}
