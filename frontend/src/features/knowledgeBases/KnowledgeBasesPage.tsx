import React, { useEffect, useState } from 'react';
import { BookOpen, FileUp, Plus, Search, Trash2 } from 'lucide-react';
import { api, type KnowledgeBaseRow, type ProviderRow, type RagDocRow } from '../../api/client';
import { confirmDialog } from '../../store/useDialogStore';
import { useI18n } from '../../i18n';

export const KnowledgeBasesPage: React.FC = () => {
  const { t } = useI18n();
  const [kbs, setKbs] = useState<KnowledgeBaseRow[]>([]);
  const [providers, setProviders] = useState<ProviderRow[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [docs, setDocs] = useState<RagDocRow[]>([]);
  const [createOpen, setCreateOpen] = useState(false);
  const [name, setName] = useState('');
  const [desc, setDesc] = useState('');
  const [embId, setEmbId] = useState('');
  const [uploading, setUploading] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<any[]>([]);

  const loadAll = async () => {
    const [kRes, pRes] = await Promise.all([
      api.get<KnowledgeBaseRow[]>('/api/v1/knowledge-bases'),
      api.get<ProviderRow[]>('/api/v1/providers'),
    ]);
    setKbs(kRes.data);
    setProviders(pRes.data.filter((p) => p.plugin_type === 'embedding'));
  };

  useEffect(() => {
    void loadAll();
  }, []);

  const loadDocs = async (kbId: string) => {
    const res = await api.get<RagDocRow[]>(`/api/v1/knowledge-bases/${kbId}/documents`);
    setDocs(res.data);
  };

  useEffect(() => {
    if (selectedId) void loadDocs(selectedId);
    else setDocs([]);
    setSearchResults([]);
  }, [selectedId]);

  const createKb = async (e: React.FormEvent) => {
    e.preventDefault();
    const res = await api.post<KnowledgeBaseRow>('/api/v1/knowledge-bases', {
      name,
      description: desc,
      embedding_provider_id: embId || null,
    });
    setCreateOpen(false);
    setName('');
    setDesc('');
    setEmbId('');
    await loadAll();
    setSelectedId(res.data.id);
  };

  const deleteKb = async (kbId: string) => {
    const ok = await confirmDialog({
      title: 'Delete Knowledge Base?',
      message: 'This knowledge base and all of its indexed documents and chunks will be permanently removed.',
      confirmLabel: 'Delete Knowledge Base',
      variant: 'danger',
    });
    if (!ok) return;
    await api.delete(`/api/v1/knowledge-bases/${kbId}`);
    if (selectedId === kbId) setSelectedId(null);
    await loadAll();
  };

  const uploadFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file || !selectedId) return;
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append('file', file);
      await api.post(`/api/v1/knowledge-bases/${selectedId}/documents`, fd, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      await Promise.all([loadDocs(selectedId), loadAll()]);
    } finally {
      setUploading(false);
      e.target.value = '';
    }
  };

  const runSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedId || !searchQuery.trim()) return;
    const res = await api.post(`/api/v1/knowledge-bases/${selectedId}/search`, { query: searchQuery, top_k: 5 });
    setSearchResults(res.data.results || []);
  };

  const selectedKb = kbs.find((k) => k.id === selectedId) || null;

  return (
    <div className="p-4 sm:p-6 lg:p-8 max-w-6xl mx-auto space-y-5 sm:space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-bold tracking-tight">{t('kb.title')}</h1>
          <p className="text-xs sm:text-sm text-slate-400 mt-1">{t('kb.subtitle')}</p>
        </div>
        <button
          onClick={() => setCreateOpen(true)}
          className="flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-[13px] font-medium text-white shadow-sm w-full sm:w-auto"
        >
          <Plus className="w-3.5 h-3.5" /> {t('kb.newKb')}
        </button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="space-y-2">
          {kbs.length === 0 && <div className="text-sm text-slate-500">{t('kb.empty')}</div>}
          {kbs.map((kb) => (
            <div
              key={kb.id}
              onClick={() => setSelectedId(kb.id)}
              className={`p-4 rounded-2xl border shadow-card cursor-pointer transition-colors ${
                selectedId === kb.id
                  ? 'border-indigo-500 bg-indigo-500/10'
                  : 'border-slate-800 bg-slate-900/60 hover:border-slate-700'
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-center gap-2">
                  <BookOpen className="w-4 h-4 text-amber-400" />
                  <span className="font-semibold text-sm">{kb.name}</span>
                </div>
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    void deleteKb(kb.id);
                  }}
                  className="p-1.5 rounded-lg hover:bg-rose-50 text-[#6E6A63] hover:text-rose-600 transition-colors"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
              {kb.description && <p className="text-xs text-slate-400 mt-1">{kb.description}</p>}
              <div className="text-[11px] text-slate-500 mt-2">
                {kb.document_count} doc(s) · {kb.chunk_count} chunk(s)
              </div>
            </div>
          ))}
        </div>

        <div className="lg:col-span-2">
          {!selectedKb ? (
            <div className="rounded-2xl border border-dashed border-slate-800 p-12 text-center text-sm text-slate-500">
              {t('kb.selectPrompt')}
            </div>
          ) : (
            <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 sm:p-5 space-y-5 shadow-card">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-800 pb-3">
                <div>
                  <h2 className="text-base font-semibold">{selectedKb.name}</h2>
                  <p className="text-xs text-slate-400">{selectedKb.description || 'No description'}</p>
                </div>
                <label className="cursor-pointer flex items-center gap-2 px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-xs font-medium text-white">
                  <FileUp className="w-3.5 h-3.5" />
                  {uploading ? 'Indexing…' : 'Upload File'}
                  <input type="file" accept=".pdf,.txt,.md,.json,.csv" onChange={uploadFile} className="hidden" />
                </label>
              </div>

              <div className="space-y-2">
                <div className="text-xs font-semibold text-slate-300">Documents ({docs.length})</div>
                {docs.length === 0 ? (
                  <p className="text-xs text-slate-500">No documents uploaded yet.</p>
                ) : (
                  <div className="space-y-1.5">
                    {docs.map((d) => (
                      <div key={d.id} className="flex items-center justify-between px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-xs">
                        <div>
                          <span className="font-medium text-slate-200">{d.filename}</span>
                          <span className="ml-2 text-slate-500">{d.chunk_count} chunks · {d.status}</span>
                        </div>
                        <button
                          onClick={async () => {
                            await api.delete(`/api/v1/knowledge-bases/${selectedKb.id}/documents/${d.id}`);
                            await Promise.all([loadDocs(selectedKb.id), loadAll()]);
                          }}
                          className="p-1.5 rounded-lg hover:bg-rose-50 text-[#6E6A63] hover:text-rose-600 transition-colors"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <form onSubmit={runSearch} className="space-y-2 pt-2 border-t border-slate-800">
                <div className="text-xs font-semibold text-slate-300">Test Retrieval Search</div>
                <div className="flex gap-2">
                  <input
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Ask a test query (e.g. por vs para rules)…"
                    className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs"
                  />
                  <button
                    type="submit"
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[#EAE4DA] bg-[#FAF8F4] hover:border-[#F7945E] hover:bg-[#FFF4ED] active:scale-[0.98] text-xs font-semibold text-[#5C5852] hover:text-[#D4622A] transition-all"
                  >
                    <Search className="w-3.5 h-3.5" /> Search
                  </button>
                </div>
                {searchResults.length > 0 && (
                  <div className="space-y-1.5 pt-1">
                    {searchResults.map((r, i) => (
                      <div key={i} className="p-2.5 rounded-lg bg-slate-950 border border-slate-800 text-xs space-y-1">
                        <div className="flex justify-between text-[11px] font-mono text-amber-400">
                          <span>{r.source}</span>
                          <span>score: {r.score}</span>
                        </div>
                        <p className="text-slate-300 whitespace-pre-wrap">{r.content}</p>
                      </div>
                    ))}
                  </div>
                )}
              </form>
            </div>
          )}
        </div>
      </div>

      {createOpen && (
        <div className="fixed inset-0 z-50 bg-[#1E1D1B]/45 backdrop-blur-[2px] flex items-center justify-center p-3 sm:p-4">
          <form onSubmit={createKb} className="w-full max-w-md max-h-[90dvh] overflow-y-auto rounded-2xl border border-slate-700 bg-slate-900 p-5 sm:p-6 space-y-4 shadow-2xl">
            <h2 className="text-base font-semibold">Create Knowledge Base</h2>
            <div>
              <label className="block text-xs text-slate-300 mb-1">Name</label>
              <input required value={name} onChange={(e) => setName(e.target.value)} placeholder="Spanish Grammar Guide" className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm" />
            </div>
            <div>
              <label className="block text-xs text-slate-300 mb-1">Description</label>
              <input value={desc} onChange={(e) => setDesc(e.target.value)} placeholder="Verb conjugations, ser/estar, por/para" className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm" />
            </div>
            <div>
              <label className="block text-xs text-slate-300 mb-1">Embedding Provider (optional — keyword fallback if blank)</label>
              <select value={embId} onChange={(e) => setEmbId(e.target.value)} className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm">
                <option value="">Keyword-only (no embeddings)</option>
                {providers.map((p) => (
                  <option key={p.id} value={p.id}>{p.name} ({p.config?.model})</option>
                ))}
              </select>
            </div>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={() => setCreateOpen(false)} className="px-3.5 py-2 rounded-lg text-[13px] text-slate-400 hover:bg-slate-800">Cancel</button>
              <button type="submit" className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-[13px] font-medium text-white">Create</button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
};
