import { describe, expect, it } from 'vitest';
import type { NodeManifest } from '../../api/client';
import {
  getLocalizedFieldTranslations,
  getLocalizedNodeCategory,
  getLocalizedNodeDescription,
  getLocalizedNodeName,
  getLocalizedPortLabel,
} from '../pluginI18n';

const sampleNode: NodeManifest = {
  node_type_id: 'working_memory',
  name: 'Working Memory',
  description: 'English desc',
  node_class: 'native',
  placement: 'middle',
  ui_category: 'Memory & RAG',
  icon: 'brain',
  color: 'purple',
  config_schema: {},
  io_inputs: [{ id: 'retrieval_input', label: 'Read (Pre-LLM)', io_type: 'text', stream_modes: ['batch'], required: false }],
  io_outputs: [],
  i18n: {
    pl: {
      name: 'Pamięć robocza',
      description: 'Polski opis',
      ui_category: 'Pamięć i RAG',
      ports: { retrieval_input: 'Odczyt (przed LLM)' },
      fields: { guaranteed_pairs: { title: 'Ostatnie pary' } },
    },
  },
};

describe('pluginI18n', () => {
  it('returns localized strings for available locale and falls back to English otherwise', () => {
    expect(getLocalizedNodeName(sampleNode, 'pl')).toBe('Pamięć robocza');
    expect(getLocalizedNodeName(sampleNode, 'es')).toBe('Working Memory');
    expect(getLocalizedNodeName(sampleNode, 'en')).toBe('Working Memory');

    expect(getLocalizedNodeDescription(sampleNode, 'pl')).toBe('Polski opis');
    expect(getLocalizedNodeDescription(sampleNode, 'es')).toBe('English desc');

    expect(getLocalizedNodeCategory(sampleNode, 'pl')).toBe('Pamięć i RAG');
    expect(getLocalizedNodeCategory(sampleNode, 'es')).toBe('Memory & RAG');

    expect(getLocalizedPortLabel(sampleNode, sampleNode.io_inputs[0], 'pl')).toBe('Odczyt (przed LLM)');
    expect(getLocalizedPortLabel(sampleNode, sampleNode.io_inputs[0], 'es')).toBe('Read (Pre-LLM)');

    expect(getLocalizedFieldTranslations(sampleNode, 'pl')?.guaranteed_pairs?.title).toBe('Ostatnie pary');
    expect(getLocalizedFieldTranslations(sampleNode, 'es')).toBeUndefined();
  });
});
