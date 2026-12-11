import { create } from 'zustand';
import { api, type CatalogGroup, type NodeManifest, type PluginManifest } from '../api/client';

interface ManifestState {
  plugins: PluginManifest[];
  nodes: NodeManifest[];
  nodeById: Record<string, NodeManifest>;
  pluginById: Record<string, PluginManifest>;
  contextCatalog: CatalogGroup[];
  loaded: boolean;
  load: () => Promise<void>;
}

export const useManifestStore = create<ManifestState>((set, get) => ({
  plugins: [],
  nodes: [],
  nodeById: {},
  pluginById: {},
  contextCatalog: [],
  loaded: false,
  load: async () => {
    if (get().loaded) return;
    const [mRes, cRes] = await Promise.all([
      api.get<{ plugins: PluginManifest[]; nodes: NodeManifest[] }>('/api/plugins/manifests'),
      api.get<{ groups: CatalogGroup[] }>('/api/plugins/llm-context-catalog'),
    ]);
    const plugins = mRes.data.plugins || [];
    const nodes = mRes.data.nodes || [];
    const nodeById: Record<string, NodeManifest> = {};
    for (const n of nodes) nodeById[n.node_type_id] = n;
    const pluginById: Record<string, PluginManifest> = {};
    for (const p of plugins) pluginById[p.plugin_id] = p;
    set({
      plugins,
      nodes,
      nodeById,
      pluginById,
      contextCatalog: cRes.data.groups || [],
      loaded: true,
    });
  },
}));
