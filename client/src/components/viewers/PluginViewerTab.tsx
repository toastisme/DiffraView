import { Puzzle } from "lucide-react"
import { TabsTrigger } from "@/components/ui/tabs"
import { Card, CardContent } from "@/components/ui/card"
import { PluginViewerTab } from "@/contexts/PluginContext"
import { usePluginIframeTheme } from "@/hooks/usePluginIframeTheme"

export function pluginTabId(tab: PluginViewerTab): `plugin:${string}` {
  return `plugin:${tab.id}`
}

export function PluginViewerTrigger({ tab }: { tab: PluginViewerTab }) {
  return (
    <TabsTrigger value={pluginTabId(tab)} className="flex-1" data-testid={`plugin-tab-${tab.id}`}>
      <Puzzle className="size-4 mr-1.5" />
      {tab.label}
    </TabsTrigger>
  )
}

export function PluginViewerPanel({ tab }: { tab: PluginViewerTab }) {
  const { iframeRef, onIframeLoad } = usePluginIframeTheme()
  return (
    <Card className="h-full overflow-hidden">
      <CardContent className="h-full overflow-hidden flex flex-col">
        <iframe
          ref={iframeRef}
          onLoad={onIframeLoad}
          scrolling="no"
          src={tab.url}
          title={tab.label}
          className="w-full flex-1 min-h-0 overflow-x-hidden"
        />
      </CardContent>
    </Card>
  )
}
