"""Starter pipeline templates contributed by this plugin.

Registry discovery aggregates these into the Studio Templates endpoint; templates are
hidden automatically when any node type they reference is missing.
"""
from __future__ import annotations

from typing import Any, Dict, List


TEMPLATES: List[Dict[str, Any]] = [{'id': 'voice_assistant',
  'name': 'Voice Assistant (DIY Alexa: STT → LLM → TTS)',
  'description': 'Full end-to-end audio pipeline: transcribes incoming voice via AIVoice/Whisper STT, keeps '
                 'conversation memory, generates a concise spoken reply with an LLM, and synthesizes audio '
                 'via AIVoice/Piper TTS. Works with both voice (input_audio) and plain text.',
  'default_slug': 'voice-assistant',
  'dag_json': {'nodes': [{'id': 'n_in',
                          'type': 'custom_node',
                          'position': {'x': 40, 'y': 200},
                          'data': {'plugin_type': 'openai_api_ingress',
                                   'placement': 'edge_ingress',
                                   'model_slug': 'voice-assistant',
                                   'description': 'Audio-capable voice assistant (accepts input_audio or '
                                                  'text, returns text + audio).',
                                   'history_mode': 'auto'}},
                         {'id': 'n_stt',
                          'type': 'custom_node',
                          'position': {'x': 280, 'y': 200},
                          'data': {'plugin_type': 'universal_stt',
                                   'placement': 'middle',
                                   'task': 'transcribe',
                                   'language': 'auto',
                                   'passthrough_text': True}},
                         {'id': 'n_persona',
                          'type': 'custom_node',
                          'position': {'x': 520, 'y': 110},
                          'data': {'plugin_type': 'persona',
                                   'placement': 'middle',
                                   'character_definition': 'You are a fast, helpful home voice assistant. '
                                                           'Reply concisely in 1–3 natural spoken sentences '
                                                           'without markdown, bullet points, or emojis, '
                                                           "matching the user's language."}},
                         {'id': 'n_wm',
                          'type': 'custom_node',
                          'position': {'x': 520, 'y': 270},
                          'data': {'plugin_type': 'working_memory',
                                   'placement': 'middle',
                                   'memory_scope': 'session_isolated',
                                   'guaranteed_pairs': 5}},
                         {'id': 'n_llm',
                          'type': 'custom_node',
                          'position': {'x': 780, 'y': 200},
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
                                   'streaming': False,
                                   'temperature': 0.6}},
                         {'id': 'n_tts',
                          'type': 'custom_node',
                          'position': {'x': 1040, 'y': 200},
                          'data': {'plugin_type': 'universal_tts',
                                   'placement': 'middle',
                                   'response_format': 'mp3',
                                   'speed': 1.0,
                                   'strip_markdown': True,
                                   'tts_trigger': 'always'}},
                         {'id': 'n_out',
                          'type': 'custom_node',
                          'position': {'x': 1300, 'y': 200},
                          'data': {'plugin_type': 'openai_api_egress',
                                   'placement': 'edge_egress',
                                   'include_usage': True}}],
               'edges': [{'id': 'e1',
                          'source': 'n_in',
                          'sourceHandle': 'text_output',
                          'target': 'n_stt',
                          'targetHandle': 'audio_input'},
                         {'id': 'e2',
                          'source': 'n_stt',
                          'sourceHandle': 'text_output',
                          'target': 'n_persona',
                          'targetHandle': 'text_input'},
                         {'id': 'e3',
                          'source': 'n_persona',
                          'sourceHandle': 'text_output',
                          'target': 'n_wm',
                          'targetHandle': 'retrieval_input'},
                         {'id': 'e4',
                          'source': 'n_wm',
                          'sourceHandle': 'retrieval_output',
                          'target': 'n_llm',
                          'targetHandle': 'text_input'},
                         {'id': 'e5',
                          'source': 'n_llm',
                          'sourceHandle': 'text_output',
                          'target': 'n_tts',
                          'targetHandle': 'text_input'},
                         {'id': 'e6',
                          'source': 'n_tts',
                          'sourceHandle': 'audio_output',
                          'target': 'n_out',
                          'targetHandle': 'text_input'},
                         {'id': 'e7',
                          'source': 'n_llm',
                          'sourceHandle': 'text_output',
                          'target': 'n_wm',
                          'targetHandle': 'updater_input'}]}},
 {'id': 'audio_stt_endpoint',
  'name': 'Speech-to-Text Gateway (Home Assistant / Whisper)',
  'description': 'Standalone STT pipeline exposed on /v1/audio/transcriptions with API key auth, rate '
                 'limits, Runs & Traces logging, and optional STT failover.',
  'default_slug': 'stt-gateway',
  'dag_json': {'nodes': [{'id': 'n_in',
                          'type': 'custom_node',
                          'position': {'x': 80, 'y': 180},
                          'data': {'plugin_type': 'openai_api_ingress',
                                   'placement': 'edge_ingress',
                                   'model_slug': 'stt-gateway',
                                   'history_mode': 'client_messages'}},
                         {'id': 'n_stt',
                          'type': 'custom_node',
                          'position': {'x': 380, 'y': 180},
                          'data': {'plugin_type': 'universal_stt',
                                   'placement': 'middle',
                                   'task': 'transcribe',
                                   'language': 'auto',
                                   'passthrough_text': False}},
                         {'id': 'n_out',
                          'type': 'custom_node',
                          'position': {'x': 680, 'y': 180},
                          'data': {'plugin_type': 'openai_api_egress',
                                   'placement': 'edge_egress',
                                   'include_usage': False}}],
               'edges': [{'id': 'e1',
                          'source': 'n_in',
                          'sourceHandle': 'text_output',
                          'target': 'n_stt',
                          'targetHandle': 'audio_input'},
                         {'id': 'e2',
                          'source': 'n_stt',
                          'sourceHandle': 'text_output',
                          'target': 'n_out',
                          'targetHandle': 'text_input'}]}}]
