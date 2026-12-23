"""Starter pipeline templates contributed by this plugin.

Registry discovery aggregates these into the Studio Templates endpoint; templates are
hidden automatically when any node type they reference is missing.
"""
from __future__ import annotations

from typing import Any, Dict, List


TEMPLATES: List[Dict[str, Any]] = [{'id': 'rag_specialist',
  'name': 'RAG Knowledge Specialist',
  'description': 'Working Memory + Query Rewriter + Knowledge Base Search + Primary/Failover LLM.',
  'default_slug': 'knowledge-specialist',
  'dag_json': {'nodes': [{'id': 'n_in',
                          'type': 'custom_node',
                          'position': {'x': 60, 'y': 200},
                          'data': {'plugin_type': 'openai_api_ingress',
                                   'placement': 'edge_ingress',
                                   'model_slug': 'knowledge-specialist',
                                   'history_mode': 'auto'}},
                         {'id': 'n_wm',
                          'type': 'custom_node',
                          'position': {'x': 320, 'y': 200},
                          'data': {'plugin_type': 'working_memory',
                                   'placement': 'middle',
                                   'memory_scope': 'session_isolated',
                                   'guaranteed_pairs': 5}},
                         {'id': 'n_qr',
                          'type': 'custom_node',
                          'position': {'x': 580, 'y': 200},
                          'data': {'plugin_type': 'query_rewriter',
                                   'placement': 'middle',
                                   'max_history_turns': 4}},
                         {'id': 'n_rag',
                          'type': 'custom_node',
                          'position': {'x': 840, 'y': 200},
                          'data': {'plugin_type': 'rag_retrieval',
                                   'placement': 'middle',
                                   'top_k': 5,
                                   'min_score': 0.15,
                                   'memory_scope': 'pipeline_global'}},
                         {'id': 'n_llm',
                          'type': 'custom_node',
                          'position': {'x': 1100, 'y': 200},
                          'data': {'plugin_type': 'universal_llm',
                                   'placement': 'middle',
                                   'system_prompt': '# ROLE\n'
                                                    '{%- if persona and persona.character_definition %}\n'
                                                    '{{ persona.character_definition }}\n'
                                                    '{%- else %}\n'
                                                    'You are a domain specialist who answers questions '
                                                    'strictly grounded in the retrieved knowledge base '
                                                    'passages. If the retrieved context does not contain the '
                                                    'answer, say so clearly instead of guessing.\n'
                                                    '{%- endif %}\n'
                                                    '<<<OPENPIPE_TURN_CONTEXT>>>\n'
                                                    '{%- if memory and memory.working_summary %}\n'
                                                    '# EARLIER CONVERSATION SUMMARY\n'
                                                    '{{ memory.working_summary }}\n'
                                                    '{%- endif %}\n'
                                                    '{%- if memory and memory.knowledge_chunks %}\n'
                                                    '\n'
                                                    '# RETRIEVED SOURCES (cite as [1], [2], ...)\n'
                                                    '{% for chunk in memory.knowledge_chunks -%}\n'
                                                    '[{{ loop.index }}{% if chunk.source %} · {{ '
                                                    'chunk.source }}{% endif %}] {{ chunk.content }}\n'
                                                    '{% endfor -%}\n'
                                                    '{%- else %}\n'
                                                    '\n'
                                                    'No knowledge base passages matched this query. Answer '
                                                    'cautiously or ask the user to clarify.\n'
                                                    '{%- endif %}\n',
                                   'streaming': True,
                                   'temperature': 0.3}},
                         {'id': 'n_out',
                          'type': 'custom_node',
                          'position': {'x': 1380, 'y': 200},
                          'data': {'plugin_type': 'openai_api_egress',
                                   'placement': 'edge_egress',
                                   'include_usage': True}}],
               'edges': [{'id': 'e1',
                          'source': 'n_in',
                          'sourceHandle': 'text_output',
                          'target': 'n_wm',
                          'targetHandle': 'retrieval_input'},
                         {'id': 'e2',
                          'source': 'n_wm',
                          'sourceHandle': 'retrieval_output',
                          'target': 'n_qr',
                          'targetHandle': 'text_input'},
                         {'id': 'e3',
                          'source': 'n_qr',
                          'sourceHandle': 'text_output',
                          'target': 'n_rag',
                          'targetHandle': 'text_input'},
                         {'id': 'e4',
                          'source': 'n_rag',
                          'sourceHandle': 'text_output',
                          'target': 'n_llm',
                          'targetHandle': 'text_input'},
                         {'id': 'e5',
                          'source': 'n_llm',
                          'sourceHandle': 'text_output',
                          'target': 'n_out',
                          'targetHandle': 'text_input'},
                         {'id': 'e6',
                          'source': 'n_llm',
                          'sourceHandle': 'text_output',
                          'target': 'n_wm',
                          'targetHandle': 'updater_input'}]}}]
