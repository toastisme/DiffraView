import React from "react";
import { TabsTrigger } from "@/components/ui/tabs";
import { cn } from "@/lib/utils";
import { useTheme } from "@/hooks/useTheme";

// Inject shimmer keyframes once at module load
const shimmerStyleEl = document.createElement("style");
shimmerStyleEl.textContent = `
  @keyframes progress-shimmer {
    0%   { background-position: 200% center; }
    100% { background-position: -200% center; }
  }
  @keyframes tab-flash {
    0%, 100% { opacity: 0; }
    50%      { opacity: 1; }
  }
`;
document.head.appendChild(shimmerStyleEl);

interface ProgressTabTriggerProps extends React.ComponentProps<typeof TabsTrigger> {
  progress: number;
  /** Change (from 0) to flash the tab once, for updates too quick for a spinner */
  flash?: number;
}

const HIGHLIGHT = "rgba(255,255,255,0.32)";
const FLASH_LIGHT = "rgba(15,23,42,0.25)";

export const ProgressTabTrigger = React.forwardRef<
  React.ElementRef<typeof TabsTrigger>,
  ProgressTabTriggerProps
>(function ProgressTabTrigger({ progress, flash = 0, style, className, children, ...props }, ref) {
  const { isDark } = useTheme();
  // overflow: hidden lets a flex item shrink below its label; min-w-fit stops that
  return (
    <TabsTrigger ref={ref} style={{ position: "relative", overflow: "hidden", ...style }} className={cn("min-w-fit", className)} {...props}>
      {progress > 0 && (
        <span
          style={{
            position: "absolute",
            inset: 0,
            transformOrigin: "left",
            transform: `scaleX(${progress / 100})`,
            transition: "transform 0.4s ease",
            background:
              `linear-gradient(90deg, rgba(255,255,255,0.08) 0%, rgba(255,255,255,0.18) 40%, ${HIGHLIGHT} 50%, rgba(255,255,255,0.18) 60%, rgba(255,255,255,0.08) 100%)`,
            backgroundSize: "200% 100%",
            animation: "progress-shimmer 2s linear infinite",
            pointerEvents: "none",
          }}
        />
      )}
      {flash > 0 && (
        <span
          key={flash}
          style={{
            position: "absolute",
            inset: 0,
            background: isDark ? HIGHLIGHT : FLASH_LIGHT,
            opacity: 0,
            animation: "tab-flash 1.6s ease-in-out",
            pointerEvents: "none",
          }}
        />
      )}
      {children}
    </TabsTrigger>
  );
});
