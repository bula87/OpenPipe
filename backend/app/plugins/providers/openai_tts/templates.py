"""Starter pipeline templates contributed by this plugin.

Registry discovery aggregates these into the Studio Templates endpoint; templates are
hidden automatically when any node type they reference is missing.
"""
from __future__ import annotations

from typing import Any, Dict, List


TEMPLATES: List[Dict[str, Any]] = [{'id': 'audio_tts_endpoint',
  'name': 'Text-to-Speech Gateway (Home Assistant / Piper)',
  'description': 'Standalone TTS pipeline exposed on /v1/audio/speech with API key auth, markdown stripping, '
                 'Runs & Traces logging, and optional TTS failover.',
  'default_slug': 'tts-gateway',
  'dag_json': {'nodes': [{'id': 'n_in',
                          'type': 'custom_node',
                          'position': {'x': 80, 'y': 180},
                          'data': {'plugin_type': 'openai_api_ingress',
                                   'placement': 'edge_ingress',
                                   'model_slug': 'tts-gateway',
                                   'history_mode': 'client_messages'}},
                         {'id': 'n_tts',
                          'type': 'custom_node',
                          'position': {'x': 380, 'y': 180},
                          'data': {'plugin_type': 'universal_tts',
                                   'placement': 'middle',
                                   'response_format': 'mp3',
                                   'speed': 1.0,
                                   'strip_markdown': True,
                                   'tts_trigger': 'always'}},
                         {'id': 'n_out',
                          'type': 'custom_node',
                          'position': {'x': 680, 'y': 180},
                          'data': {'plugin_type': 'openai_api_egress',
                                   'placement': 'edge_egress',
                                   'include_usage': False}}],
               'edges': [{'id': 'e1',
                          'source': 'n_in',
                          'sourceHandle': 'text_output',
                          'target': 'n_tts',
                          'targetHandle': 'text_input'},
                         {'id': 'e2',
                          'source': 'n_tts',
                          'sourceHandle': 'audio_output',
                          'target': 'n_out',
                          'targetHandle': 'text_input'}]}}]
