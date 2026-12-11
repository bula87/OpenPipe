import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import {
  ReactFlow,
  ReactFlowProvider,
  Background,
  Controls,
  addEdge,
  useNodesState,
  useEdgesState,
  type Connection,
  type Edge,
  type Node,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Code2,
  Layers,
  Play,
  Plus,
  Save,
  X,
} from 'lucide-react';
import {
  api,
  type KnowledgeBaseRow,
  type NodeManifest,
  type PipelineRow,
  type ProviderRow,
  type ValidationResult,
} from '../../api/client';
import { useManifestStore } from '../../store/useManifestStore';
import { JsonSchemaForm } from '../../components/JsonSchemaForm';
import { UniversalNode } from './dag/UniversalNode';
import { DeletableEdge } from './dag/DeletableEdge';
import { checkPortCompatibility } from './dag/compatibility';
import { alertDialog } from '../../store/useDialogStore';
import { useI18n } from '../../i18n';
import {
  getLocalizedFieldTranslations,
  getLocalizedNodeCategory,
  getLocalizedNodeDescription,
  getLocalizedNodeName,
} from '../../i18n/pluginI18n';

const nodeTypes = { custom_node: UniversalNode };
const edgeTypes = { default: DeletableEdge };

function DagEditorInner() {
  const { locale, t } = useI18n();
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();

  const loadManifests = useManifestStore((s) => s.load);
  const manifestNodes = useManifestStore((s) => s.nodes);
  const nodeById = useManifestStore((s) => s.nodeById);

  const [pipeline, setPipeline] = useState<PipelineRow | null>(null);
  const [nodes, setNodes, onNodesChange] = useNodesState<Node>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [providers, setProviders] = useState<ProviderRow[]>([]);
  const [kbs, setKbs] = useState<KnowledgeBaseRow[]>([]);
  const [validation, setValidation] = useState<ValidationResult | null>(null);
  const [saving, setSaving] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [snippetOpen, setSnippetOpen] = useState(false);
  const [valPanelOpen, setValPanelOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);

  useEffect(() => {
    void loadManifests();
    Promise.all([
      api.get<ProviderRow[]>('/api/v1/providers'),
      api.get<KnowledgeBaseRow[]>('/api/v1/knowledge-bases'),
    ]).then(([pRes, kRes]) => {
      setProviders(pRes.data);
      setKbs(kRes.data);
    });
  }, [loadManifests]);

  const runValidation = useCallback(
    async (nextNodes: Node[], nextEdges: Edge[]) => {
      const res = await api.post<ValidationResult>(
        '/api/v1/pipelines/validate-pipeline',
        { nodes: nextNodes, edges: nextEdges },
        { params: { pipeline_id: id } },
      );
      setValidation(res.data);

      const errByNode: Record<string, string> = {};
      const warnByNode: Record<string, string> = {};
      for (const er of res.data.errors) if (er.node_id) errByNode[er.node_id] = er.message;
      for (const wr of res.data.warnings) if (wr.node_id) warnByNode[wr.node_id] = wr.message;

      setNodes((nds) =>
        nds.map((n) => ({
          ...n,
          data: {
            ...n.data,
            validationError: errByNode[n.id],
            validationWarning: warnByNode[n.id],
          },
        })),
      );
    },
    [id, setNodes],
  );

  useEffect(() => {
    if (!id) return;
    api.get<PipelineRow>(`/api/v1/pipelines/${id}`).then((res) => {
      setPipeline(res.data);
      const loadedNodes = (res.data.dag_json?.nodes || []).map((n: any) => ({
        ...n,
        type: 'custom_node',
      }));
      const loadedEdges = (res.data.dag_json?.edges || []).map((e: any) => ({
        ...e,
        animated: false,
      }));
      setNodes(loadedNodes);
      setEdges(loadedEdges);
      void runValidation(loadedNodes, loadedEdges);
    });
  }, [id, setNodes, setEdges, runValidation]);

  const handleSave = useCallback(
    async (explicitEnabled?: boolean) => {
      if (!id || !pipeline) return;
      setSaving(true);
      try {
        const cleanNodes = nodes.map((n) => {
          const { validationError, validationWarning, ...rest } = (n.data || {}) as Record<string, any>;
          return { ...n, data: rest };
        });
        const res = await api.put<PipelineRow & { validation: ValidationResult }>(`/api/v1/pipelines/${id}`, {
          dag_json: { nodes: cleanNodes, edges },
          ...(explicitEnabled !== undefined ? { is_enabled: explicitEnabled } : {}),
        });
        setPipeline(res.data);
        setValidation(res.data.validation);
        setDirty(false);
      } finally {
        setSaving(false);
      }
    },
    [id, pipeline, nodes, edges],
  );

  const valTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    if (!dirty) return;
    if (valTimer.current) clearTimeout(valTimer.current);
    valTimer.current = setTimeout(() => {
      void runValidation(nodes, edges);
    }, 900);
    return () => {
      if (valTimer.current) clearTimeout(valTimer.current);
    };
  }, [dirty, nodes, edges, runValidation]);

  const onConnect = useCallback(
    (conn: Connection) => {
      const srcNode = nodes.find((n) => n.id === conn.source);
      const tgtNode = nodes.find((n) => n.id === conn.target);
      const srcManifest = srcNode ? nodeById[String(srcNode.data?.plugin_type || '')] : undefined;
      const tgtManifest = tgtNode ? nodeById[String(tgtNode.data?.plugin_type || '')] : undefined;
      const sp = srcManifest?.io_outputs.find((p) => p.id === conn.sourceHandle) || srcManifest?.io_outputs[0];
      const tp = tgtManifest?.io_inputs.find((p) => p.id === conn.targetHandle) || tgtManifest?.io_inputs[0];
      if (sp && tp) {
        const compat = checkPortCompatibility(sp, tp);
        if (compat.level === 'hard') {
          void alertDialog({
            title: 'Incompatible Connection',
            message: compat.message || 'These two node ports cannot be connected.',
            buttonLabel: 'Got it',
            variant: 'warning',
          });
          return;
        }
      }
      setEdges((eds) => addEdge(conn, eds));
      setDirty(true);
    },
    [nodes, nodeById, setEdges],
  );

  const addNodeToCanvas = (m: NodeManifest) => {
    const newId = `n_${m.node_type_id}_${Math.random().toString(36).slice(2, 7)}`;
    const defaults: Record<string, any> = {
      plugin_type: m.node_type_id,
      placement: m.placement,
    };
    const props = m.config_schema?.properties || {};
    for (const [k, v] of Object.entries<any>(props)) {
      if (v.default !== undefined && v.type !== 'null') defaults[k] = v.default;
    }
    const offset = nodes.length * 24;
    const newNode: Node = {
      id: newId,
      type: 'custom_node',
      position: { x: 140 + (offset % 320), y: 100 + (offset % 220) },
      data: defaults,
    };
    setNodes((nds) => [...nds, newNode]);
    setPaletteOpen(false);
    setSelectedNodeId(newId);
    setDirty(true);
  };

  const selectedNode = useMemo(() => nodes.find((n) => n.id === selectedNodeId) || null, [nodes, selectedNodeId]);
  const selectedManifest = selectedNode ? nodeById[String(selectedNode.data?.plugin_type || '')] : undefined;

  const updateSelectedNodeData = (nextForm: Record<string, any>) => {
    if (!selectedNodeId) return;
    setNodes((nds) =>
      nds.map((n) =>
        n.id === selectedNodeId
          ? {
              ...n,
              data: {
                plugin_type: n.data.plugin_type,
                placement: n.data.placement,
                ...nextForm,
              },
            }
          : n,
      ),
    );
    setDirty(true);
  };

  const groupedPalette = useMemo(() => {
    const groups: Record<string, NodeManifest[]> = {};
    for (const n of manifestNodes) {
      const cat = getLocalizedNodeCategory(n, locale);
      if (!groups[cat]) groups[cat] = [];
      groups[cat].push(n);
    }
    return groups;
  }, [manifestNodes, locale]);

  const primarySlug = pipeline?.exposed_models?.[0] || 'my-model';
  const errCount = validation?.errors?.length || 0;
  const warnCount = validation?.warnings?.length || 0;

  const paletteContent = (
    <div className="space-y-4">
      {Object.entries(groupedPalette).map(([cat, list]) => (
        <div key={cat} className="space-y-1.5">
          <div className="text-[11px] font-medium text-slate-500">{cat}</div>
          {list.map((m) => (
            <button
              key={m.node_type_id}
              onClick={() => addNodeToCanvas(m)}
              className="w-full text-left px-3 py-2.5 rounded-lg border border-slate-800 bg-slate-900 hover:border-indigo-500/50 hover:bg-slate-800/80 transition-colors flex items-center justify-between gap-2"
            >
              <div className="min-w-0">
                <div className="text-xs font-medium text-slate-200 truncate">{getLocalizedNodeName(m, locale)}</div>
                <div className="text-[10px] text-slate-500 truncate">{m.node_type_id}</div>
              </div>
              <Plus className="w-4 h-4 text-slate-500 shrink-0" />
            </button>
          ))}
        </div>
      ))}
    </div>
  );

  return (
    <div className="flex flex-col h-[100dvh] w-screen bg-slate-950 text-slate-100 overflow-hidden">
      {/* Responsive Top Toolbar */}
      <header className="shrink-0 min-h-14 border-b border-slate-800 bg-slate-900/95 px-2.5 sm:px-4 py-2 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <button
            onClick={() => navigate('/pipelines')}
            className="p-2 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-slate-100 shrink-0"
            title={t('dag.backTitle')}
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <div className="min-w-0">
            <div className="text-xs sm:text-sm font-semibold truncate">{pipeline?.name || 'Loading…'}</div>
            <div className="text-[10px] sm:text-[11px] font-mono text-indigo-300 truncate">{primarySlug}</div>
          </div>
        </div>

        <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
          {/* Mobile Add Node Trigger */}
          <button
            onClick={() => {
              setSelectedNodeId(null);
              setPaletteOpen((o) => !o);
            }}
            className="lg:hidden flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-medium text-slate-100"
            title={t('dag.addNode')}
          >
            <Layers className="w-3.5 h-3.5 text-indigo-400" />
            <span className="hidden xs:inline">{t('dag.nodes')}</span>
          </button>

          <button
            onClick={() => setValPanelOpen((o) => !o)}
            title={t('dag.validationReport')}
            className={`flex items-center gap-1 px-2 sm:px-2.5 py-1.5 rounded-lg text-xs font-medium border ${
              errCount > 0
                ? 'border-rose-500/40 bg-rose-500/10 text-rose-300'
                : warnCount > 0
                  ? 'border-amber-500/40 bg-amber-500/10 text-amber-300'
                  : 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
            }`}
          >
            {errCount > 0 ? (
              <AlertCircle className="w-3.5 h-3.5" />
            ) : warnCount > 0 ? (
              <AlertTriangle className="w-3.5 h-3.5" />
            ) : (
              <CheckCircle2 className="w-3.5 h-3.5" />
            )}
            <span className="hidden sm:inline">
              {errCount > 0
                ? t('dag.errorsCount', { count: errCount })
                : warnCount > 0
                  ? t('dag.warningsCount', { count: warnCount })
                  : t('dag.valid')}
            </span>
          </button>

          <button
            onClick={() => setSnippetOpen(true)}
            title={t('dag.snippet')}
            className="flex items-center gap-1.5 p-1.5 sm:px-3 sm:py-1.5 rounded-lg border border-slate-700 hover:bg-slate-800 text-xs text-slate-200"
          >
            <Code2 className="w-3.5 h-3.5" />
            <span className="hidden md:inline">{t('dag.snippet')}</span>
          </button>

          <button
            onClick={() => navigate(`/playground?model=${encodeURIComponent(primarySlug)}`)}
            title={t('nav.chat')}
            className="flex items-center gap-1.5 p-1.5 sm:px-3 sm:py-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 hover:bg-emerald-500/20 text-xs font-medium text-emerald-300"
          >
            <Play className="w-3.5 h-3.5" />
            <span className="hidden md:inline">{t('nav.chat')}</span>
          </button>

          <button
            onClick={() => handleSave(!pipeline?.is_enabled)}
            className={`px-2 sm:px-3 py-1.5 rounded-lg text-[11px] sm:text-xs font-medium border ${
              pipeline?.is_enabled
                ? 'border-emerald-500/50 bg-emerald-600/20 text-emerald-300'
                : 'border-slate-700 bg-slate-800 text-slate-300'
            }`}
          >
            {pipeline?.is_enabled ? t('common.enabled') : t('common.disabled')}
          </button>

          <button
            disabled={saving}
            onClick={() => handleSave()}
            className="flex items-center gap-1 px-2.5 sm:px-3.5 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-xs font-medium text-white"
          >
            <Save className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">{saving ? t('dag.saving') : dirty ? `${t('dag.save')}*` : t('common.saved')}</span>
          </button>
        </div>
      </header>

      <div className="flex-1 flex min-h-0 relative overflow-hidden">
        {/* Desktop Left Node Palette */}
        <aside className="hidden lg:block w-60 shrink-0 border-r border-slate-800 bg-slate-900/60 overflow-y-auto p-3 space-y-4">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            {t('dag.addNode')}
          </div>
          {paletteContent}
        </aside>

        {/* Mobile / Tablet Slide-Over Node Palette */}
        {paletteOpen && (
          <div className="lg:hidden fixed inset-0 z-40 flex">
            <div className="fixed inset-0 bg-black/60" onClick={() => setPaletteOpen(false)} />
            <aside className="relative z-10 w-72 max-w-[85vw] h-full bg-slate-900 border-r border-slate-700 p-4 overflow-y-auto safe-pb shadow-2xl">
              <div className="flex items-center justify-between pb-3 mb-3 border-b border-slate-800">
                <span className="text-xs font-semibold uppercase tracking-wider text-slate-300">{t('dag.addNode')}</span>
                <button onClick={() => setPaletteOpen(false)} className="p-1 rounded hover:bg-slate-800 text-slate-400">
                  <X className="w-4 h-4" />
                </button>
              </div>
              {paletteContent}
            </aside>
          </div>
        )}

        {/* Center React Flow Canvas */}
        <div className="flex-1 relative min-w-0">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            nodeTypes={nodeTypes}
            edgeTypes={edgeTypes}
            onNodesChange={(changes) => {
              onNodesChange(changes);
              setDirty(true);
            }}
            onEdgesChange={(changes) => {
              onEdgesChange(changes);
              setDirty(true);
            }}
            onConnect={onConnect}
            onNodeClick={(_, node) => {
              setPaletteOpen(false);
              setSelectedNodeId(node.id);
            }}
            onPaneClick={() => setSelectedNodeId(null)}
            fitView
            deleteKeyCode={['Delete', 'Backspace']}
          >
            <Background color="#1e293b" gap={20} />
            <Controls />
          </ReactFlow>

          {valPanelOpen && validation && (
            <div className="absolute top-3 left-2 right-2 sm:left-auto sm:right-3 z-20 sm:w-80 max-h-72 overflow-y-auto rounded-xl border border-slate-700 bg-slate-900/95 p-3 shadow-2xl space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold">{t('dag.validationReport')}</span>
                <button onClick={() => setValPanelOpen(false)} className="text-slate-400 hover:text-slate-100">
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
              {validation.errors.length === 0 && validation.warnings.length === 0 && (
                <p className="text-xs text-emerald-400">{t('dag.allGood')}</p>
              )}
              {validation.errors.map((e, i) => (
                <div
                  key={`e-${i}`}
                  onClick={() => {
                    if (e.node_id) setSelectedNodeId(e.node_id);
                    setValPanelOpen(false);
                  }}
                  className="p-2 rounded bg-rose-500/10 border border-rose-500/30 text-[11px] text-rose-300 cursor-pointer"
                >
                  {e.message}
                </div>
              ))}
              {validation.warnings.map((w, i) => (
                <div
                  key={`w-${i}`}
                  onClick={() => {
                    if (w.node_id) setSelectedNodeId(w.node_id);
                    setValPanelOpen(false);
                  }}
                  className="p-2 rounded bg-amber-500/10 border border-amber-500/30 text-[11px] text-amber-300 cursor-pointer"
                >
                  {w.message}
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Node Config Drawer: Side panel on desktop, Bottom Sheet on mobile */}
        {selectedNode && selectedManifest && (
          <>
            <div
              className="lg:hidden fixed inset-0 z-30 bg-black/50"
              onClick={() => setSelectedNodeId(null)}
            />
            <aside className="fixed inset-x-0 bottom-0 z-40 max-h-[82dvh] rounded-t-2xl border-t border-slate-700 lg:static lg:inset-auto lg:z-auto lg:max-h-none lg:rounded-none lg:border-t-0 lg:border-l lg:border-slate-800 lg:w-96 shrink-0 bg-slate-900 overflow-y-auto p-4 safe-pb space-y-4 shadow-2xl">
              <div className="lg:hidden w-10 h-1 rounded-full bg-slate-700 mx-auto -mt-1 mb-1" />
              <div className="flex items-start justify-between gap-2 border-b border-slate-800 pb-3">
                <div>
                  <h3 className="text-sm font-semibold text-slate-100">
                    {getLocalizedNodeName(selectedManifest, locale)}
                  </h3>
                  <p className="text-[11px] text-slate-400 mt-0.5">
                    {getLocalizedNodeDescription(selectedManifest, locale)}
                  </p>
                </div>
                <button onClick={() => setSelectedNodeId(null)} className="p-1.5 rounded hover:bg-slate-800 text-slate-400">
                  <X className="w-4 h-4" />
                </button>
              </div>
              <JsonSchemaForm
                schema={selectedManifest.config_schema}
                formData={(selectedNode.data || {}) as Record<string, any>}
                onChange={updateSelectedNodeData}
                providers={providers}
                knowledgeBases={kbs}
                widgetContext={{ pipeline_id: id, node_id: selectedNode.id }}
                fieldTranslations={getLocalizedFieldTranslations(selectedManifest, locale)}
              />
            </aside>
          </>
        )}
      </div>

      {snippetOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-3 sm:p-4">
          <div className="w-full max-w-2xl max-h-[90dvh] overflow-y-auto rounded-xl border border-slate-700 bg-slate-900 p-4 sm:p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-sm sm:text-base font-semibold">Connect External Tools to "{primarySlug}"</h2>
              <button onClick={() => setSnippetOpen(false)} className="text-slate-400 hover:text-slate-100">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="space-y-3 text-xs">
              <div>
                <div className="text-slate-400 mb-1">OpenAI Base URL (Open WebUI, Cursor, Continue, ChatBox):</div>
                <pre className="p-2.5 rounded bg-slate-950 border border-slate-800 font-mono text-emerald-300 overflow-x-auto">
                  {`${window.location.origin}/v1`}
                </pre>
              </div>
              <div>
                <div className="text-slate-400 mb-1">curl (streaming):</div>
                <pre className="p-2.5 rounded bg-slate-950 border border-slate-800 font-mono text-slate-200 overflow-x-auto">
{`curl ${window.location.origin}/v1/chat/completions \\
  -H "Content-Type: application/json" \\
  -H "Authorization: Bearer YOUR_API_KEY" \\
  -d '{"model":"${primarySlug}","stream":true,"user":"student-1","messages":[{"role":"user","content":"Hola! Explain por vs para."}]}'`}
                </pre>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export const PipelineDagEditor: React.FC = () => (
  <ReactFlowProvider>
    <DagEditorInner />
  </ReactFlowProvider>
);
