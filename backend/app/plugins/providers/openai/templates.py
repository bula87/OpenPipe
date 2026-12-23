"""Starter pipeline templates contributed by this plugin.

Registry discovery aggregates these into the Studio Templates endpoint; templates are
hidden automatically when any node type they reference is missing.
"""
from __future__ import annotations

from typing import Any, Dict, List


TEMPLATES: List[Dict[str, Any]] = [{'id': 'simple_role',
  'name': 'Simple Role Assistant',
  'description': 'Minimal Role/Persona + LLM + OpenAI API Input/Output.',
  'default_slug': 'role-assistant',
  'dag_json': {'nodes': [{'id': 'n_in',
                          'type': 'custom_node',
                          'position': {'x': 80, 'y': 180},
                          'data': {'plugin_type': 'openai_api_ingress',
                                   'placement': 'edge_ingress',
                                   'model_slug': 'role-assistant',
                                   'history_mode': 'auto'}},
                         {'id': 'n_persona',
                          'type': 'custom_node',
                          'position': {'x': 360, 'y': 180},
                          'data': {'plugin_type': 'persona',
                                   'placement': 'middle',
                                   'character_definition': 'You are a concise, expert software engineering '
                                                           'mentor.'}},
                         {'id': 'n_llm',
                          'type': 'custom_node',
                          'position': {'x': 640, 'y': 180},
                          'data': {'plugin_type': 'universal_llm',
                                   'placement': 'middle',
                                   'system_prompt': '# ROLE & IDENTITY\n'
                                                    '{%- if persona and persona.character_definition %}\n'
                                                    '{{ persona.character_definition }}\n'
                                                    '{%- else %}\n'
                                                    'You are a helpful, accurate, and concise AI assistant.\n'
                                                    '{%- endif %}\n'
                                                    '{%- if caller and caller.system_prompt %}\n'
                                                    '\n'
                                                    '# CALLER INSTRUCTIONS\n'
                                                    '{{ caller.system_prompt }}\n'
                                                    '{%- endif %}\n'
                                                    '<<<OPENPIPE_TURN_CONTEXT>>>\n'
                                                    '{%- if state %}\n'
                                                    '# SESSION STATE\n'
                                                    '{{ state | tojson(indent=2) }}\n'
                                                    '{%- endif %}\n'
                                                    '{%- if progression and progression.summary_block %}\n'
                                                    '\n'
                                                    '{{ progression.summary_block }}\n'
                                                    '{%- endif %}\n'
                                                    '{%- if memory and memory.semantic_facts %}\n'
                                                    '\n'
                                                    '# LONG-TERM MEMORY\n'
                                                    '{{ memory.semantic_facts }}\n'
                                                    '{%- endif %}\n'
                                                    '{%- if memory and memory.working_summary %}\n'
                                                    '\n'
                                                    '# CONVERSATION SUMMARY\n'
                                                    '{{ memory.working_summary }}\n'
                                                    '{%- endif %}\n'
                                                    '{%- if memory and memory.knowledge_chunks %}\n'
                                                    '\n'
                                                    '# RETRIEVED KNOWLEDGE\n'
                                                    '{% for chunk in memory.knowledge_chunks -%}\n'
                                                    '[{{ loop.index }}{% if chunk.source %} · {{ '
                                                    'chunk.source }}{% endif %}] {{ chunk.content }}\n'
                                                    '{% endfor -%}\n'
                                                    '{%- endif %}\n'
                                                    '{%- if environmental and environmental.local_time %}\n'
                                                    '\n'
                                                    '# LOCAL CONTEXT\n'
                                                    'Time: {{ environmental.local_time }} ({{ '
                                                    "environmental.timezone | default('UTC') }}){% if "
                                                    'environmental.location %}, Location: {{ '
                                                    'environmental.location }}{% endif %}{% if '
                                                    'environmental.weather %}, Weather: {{ '
                                                    'environmental.weather }}{% endif %}\n'
                                                    '{%- endif %}\n',
                                   'streaming': True,
                                   'temperature': 0.7}},
                         {'id': 'n_out',
                          'type': 'custom_node',
                          'position': {'x': 920, 'y': 180},
                          'data': {'plugin_type': 'openai_api_egress',
                                   'placement': 'edge_egress',
                                   'include_usage': True}}],
               'edges': [{'id': 'e1',
                          'source': 'n_in',
                          'sourceHandle': 'text_output',
                          'target': 'n_persona',
                          'targetHandle': 'text_input'},
                         {'id': 'e2',
                          'source': 'n_persona',
                          'sourceHandle': 'text_output',
                          'target': 'n_llm',
                          'targetHandle': 'text_input'},
                         {'id': 'e3',
                          'source': 'n_llm',
                          'sourceHandle': 'text_output',
                          'target': 'n_out',
                          'targetHandle': 'text_input'}]}},
 {'id': 'blank',
  'name': 'Blank OpenAI Pipeline',
  'description': 'Bare minimum OpenAI API Input → LLM Processor → OpenAI API Output.',
  'default_slug': 'custom-model',
  'dag_json': {'nodes': [{'id': 'n_in',
                          'type': 'custom_node',
                          'position': {'x': 100, 'y': 180},
                          'data': {'plugin_type': 'openai_api_ingress',
                                   'placement': 'edge_ingress',
                                   'model_slug': 'custom-model',
                                   'history_mode': 'auto'}},
                         {'id': 'n_llm',
                          'type': 'custom_node',
                          'position': {'x': 420, 'y': 180},
                          'data': {'plugin_type': 'universal_llm',
                                   'placement': 'middle',
                                   'system_prompt': '# ROLE & IDENTITY\n'
                                                    '{%- if persona and persona.character_definition %}\n'
                                                    '{{ persona.character_definition }}\n'
                                                    '{%- else %}\n'
                                                    'You are a helpful, accurate, and concise AI assistant.\n'
                                                    '{%- endif %}\n'
                                                    '{%- if caller and caller.system_prompt %}\n'
                                                    '\n'
                                                    '# CALLER INSTRUCTIONS\n'
                                                    '{{ caller.system_prompt }}\n'
                                                    '{%- endif %}\n'
                                                    '<<<OPENPIPE_TURN_CONTEXT>>>\n'
                                                    '{%- if state %}\n'
                                                    '# SESSION STATE\n'
                                                    '{{ state | tojson(indent=2) }}\n'
                                                    '{%- endif %}\n'
                                                    '{%- if progression and progression.summary_block %}\n'
                                                    '\n'
                                                    '{{ progression.summary_block }}\n'
                                                    '{%- endif %}\n'
                                                    '{%- if memory and memory.semantic_facts %}\n'
                                                    '\n'
                                                    '# LONG-TERM MEMORY\n'
                                                    '{{ memory.semantic_facts }}\n'
                                                    '{%- endif %}\n'
                                                    '{%- if memory and memory.working_summary %}\n'
                                                    '\n'
                                                    '# CONVERSATION SUMMARY\n'
                                                    '{{ memory.working_summary }}\n'
                                                    '{%- endif %}\n'
                                                    '{%- if memory and memory.knowledge_chunks %}\n'
                                                    '\n'
                                                    '# RETRIEVED KNOWLEDGE\n'
                                                    '{% for chunk in memory.knowledge_chunks -%}\n'
                                                    '[{{ loop.index }}{% if chunk.source %} · {{ '
                                                    'chunk.source }}{% endif %}] {{ chunk.content }}\n'
                                                    '{% endfor -%}\n'
                                                    '{%- endif %}\n'
                                                    '{%- if environmental and environmental.local_time %}\n'
                                                    '\n'
                                                    '# LOCAL CONTEXT\n'
                                                    'Time: {{ environmental.local_time }} ({{ '
                                                    "environmental.timezone | default('UTC') }}){% if "
                                                    'environmental.location %}, Location: {{ '
                                                    'environmental.location }}{% endif %}{% if '
                                                    'environmental.weather %}, Weather: {{ '
                                                    'environmental.weather }}{% endif %}\n'
                                                    '{%- endif %}\n',
                                   'streaming': True}},
                         {'id': 'n_out',
                          'type': 'custom_node',
                          'position': {'x': 740, 'y': 180},
                          'data': {'plugin_type': 'openai_api_egress',
                                   'placement': 'edge_egress',
                                   'include_usage': True}}],
               'edges': [{'id': 'e1',
                          'source': 'n_in',
                          'sourceHandle': 'text_output',
                          'target': 'n_llm',
                          'targetHandle': 'text_input'},
                         {'id': 'e2',
                          'source': 'n_llm',
                          'sourceHandle': 'text_output',
                          'target': 'n_out',
                          'targetHandle': 'text_input'}]}}]
