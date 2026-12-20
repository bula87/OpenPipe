import axios from 'axios';
import { showToast } from '../store/useToastStore';

export const api = axios.create({
  baseURL: '',
  withCredentials: true,
  headers: { 'Content-Type': 'application/json' },
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error?.response?.status;
    const url: string = error?.config?.url || '';
    if (status === 401 && !url.includes('/api/v1/auth/')) {
      window.dispatchEvent(new CustomEvent('openpipe:auth-required'));
    } else if (!url.includes('/api/v1/auth/') && (!status || status >= 500 || status === 429)) {
      const detail = error?.response?.data?.detail || error?.response?.data?.error?.message;
      showToast(
        typeof detail === 'string' && detail.trim()
          ? detail
          : status === 429
            ? 'Rate limit exceeded. Please wait a moment and try again.'
            : 'Network or server error. Please try again.',
        'error',
      );
    }
    return Promise.reject(error);
  },
);

export interface AuthStatus {
  configured: boolean;
  authenticated: boolean;
  managed_by_env: boolean;
}

export interface IOPortDecl {
  id: string;
  label: string;
  io_type: 'text' | 'image' | 'any';
  stream_modes: string[];
  required: boolean;
}

export interface FieldTranslation {
  title?: string | null;
  description?: string | null;
  placeholder?: string | null;
  enumNames?: string[] | null;
}

export interface NodeTranslation {
  name?: string | null;
  description?: string | null;
  ui_category?: string | null;
  ports?: Record<string, string>;
  fields?: Record<string, FieldTranslation>;
}

export interface PluginTranslation {
  name?: string | null;
  description?: string | null;
}

export interface NodeManifest {
  node_type_id: string;
  name: string;
  description: string;
  node_class: 'native' | 'dependent';
  placement: 'edge_ingress' | 'edge_egress' | 'middle';
  ui_category: string;
  icon: string;
  color: string;
  config_schema: Record<string, any>;
  io_inputs: IOPortDecl[];
  io_outputs: IOPortDecl[];
  i18n?: Record<string, NodeTranslation>;
}

export interface PluginManifest {
  plugin_id: string;
  name: string;
  description: string;
  plugin_category: 'endpoint' | 'provider' | 'utility';
  icon: string;
  instance_schema?: Record<string, any> | null;
  provided_nodes: NodeManifest[];
  capability?: string | null;
  capability_node_blueprint?: NodeManifest | null;
  i18n?: Record<string, PluginTranslation>;
}

export interface CatalogChip {
  tag: string;
  hint: string;
  contributor_plugin_id?: string | null;
  contributor_node_type_id?: string | null;
}

export interface CatalogGroup {
  namespace: string;
  label: string;
  icon: string;
  description: string;
  chips: CatalogChip[];
}

export interface PipelineRow {
  id: string;
  name: string;
  description: string;
  dag_json: { nodes: any[]; edges: any[] };
  is_enabled: boolean;
  debug_enabled: boolean;
  exposed_models: string[];
  created_at: string;
  updated_at: string;
}

export interface PipelineTemplate {
  id: string;
  name: string;
  description: string;
  default_slug: string;
  node_count: number;
}

export interface ProviderRow {
  id: string;
  name: string;
  plugin_type: string;
  plugin_subtype: string;
  config: Record<string, any>;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeBaseRow {
  id: string;
  name: string;
  description: string;
  embedding_provider_id?: string | null;
  chunk_size: number;
  chunk_overlap: number;
  document_count: number;
  chunk_count: number;
  system_managed: boolean;
  created_at: string;
  updated_at: string;
}

export interface RagDocRow {
  id: string;
  knowledge_base_id: string;
  filename: string;
  content_type: string;
  file_size: number;
  chunk_count: number;
  status: string;
  error_message?: string | null;
  created_at: string;
}

export interface ApiKeyRow {
  id: string;
  name: string;
  key_prefix: string;
  allowed_models: string[];
  rate_limit_per_min?: number | null;
  rate_limit_per_day?: number | null;
  is_active: boolean;
  last_used_at?: string | null;
  created_at: string;
  key_plaintext?: string;
}

export interface ValidationIssue {
  code: string;
  severity: 'error' | 'warning';
  node_id?: string | null;
  message: string;
}

export interface ValidationResult {
  valid: boolean;
  edges: { edge_id: string; source: string; target: string; severity: 'compatible' | 'soft' | 'hard'; message: string }[];
  errors: ValidationIssue[];
  warnings: ValidationIssue[];
}

export interface RunStep {
  node_id: string;
  node_type: string;
  node_name: string;
  input_port?: string | null;
  output_ports: string[];
  duration_ms: number;
  status: string;
  summary: string;
  details: Record<string, any>;
}

export interface RunTrace {
  run_id: string;
  pipeline_id: string;
  pipeline_name: string;
  model_slug: string;
  session_id: string;
  started_at?: string;
  total_ms: number;
  status: string;
  failover_used: boolean;
  usage: { prompt_tokens?: number; completion_tokens?: number; total_tokens?: number };
  error?: string | null;
  steps: RunStep[];
}

export interface ChatSessionSummary {
  id: string;
  title: string;
  model_slug: string;
  pipeline_id?: string | null;
  pinned: boolean;
  message_count: number;
  last_message_preview: string;
  progression_stage?: string | null;
  progression_readiness?: number | null;
  progression_phase?: string | null;
  has_active_quiz?: boolean | null;
  is_generating?: boolean;
  generating_content?: string;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface ChatMessageRow {
  id: string;
  session_id: string;
  role: 'user' | 'assistant';
  content: string;
  run_id?: string | null;
  metadata_json?: Record<string, any> | null;
  created_at?: string | null;
}

export interface ChatSessionDetail extends ChatSessionSummary {
  messages: ChatMessageRow[];
}
