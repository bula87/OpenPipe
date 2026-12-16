import React from 'react';
import { type FieldTranslation, type KnowledgeBaseRow, type ProviderRow } from '../api/client';
import { useI18n } from '../i18n';
import { useManifestStore } from '../store/useManifestStore';
import { FieldWrapper } from './form/FieldWrapper';
import { JinjaTemplateField } from './form/JinjaTemplateField';
import { ActionButtonField } from './form/ActionButtonField';
import { ProgressionStagesField, QuestionTypesField } from './form/ProgressionFormFields';

interface JsonSchemaFormProps {
  schema: Record<string, any> | null | undefined;
  formData: Record<string, any>;
  onChange: (next: Record<string, any>) => void;
  providers?: ProviderRow[];
  knowledgeBases?: KnowledgeBaseRow[];
  widgetContext?: Record<string, any>;
  fieldTranslations?: Record<string, FieldTranslation>;
}

function isFieldVisible(fieldSchema: Record<string, any>, formData: Record<string, any>, allProps: Record<string, any>): boolean {
  const rule = fieldSchema['ui:visible_when'];
  if (!rule || typeof rule !== 'object') return true;
  const target = rule.field;
  if (typeof target !== 'string') return true;
  let actual = formData?.[target];
  if (actual === undefined || actual === null || actual === '') {
    actual = allProps?.[target]?.default;
  }
  if ('equals' in rule) {
    return Array.isArray(rule.equals) ? rule.equals.includes(actual) : rule.equals === actual;
  }
  return true;
}

export const JsonSchemaForm: React.FC<JsonSchemaFormProps> = ({
  schema,
  formData,
  onChange,
  providers = [],
  knowledgeBases = [],
  widgetContext = {},
  fieldTranslations,
}) => {
  const { t } = useI18n();
  const contextCatalog = useManifestStore((s) => s.contextCatalog);
  const properties: Record<string, any> = schema?.properties ?? {};
  const required = new Set<string>(schema?.required ?? []);

  if (!schema || Object.keys(properties).length === 0) {
    return <p className="text-xs italic text-slate-500">This node has no configurable settings.</p>;
  }

  const setField = (key: string, val: any) => {
    onChange({ ...formData, [key]: val });
  };

  return (
    <div className="space-y-4">
      {Object.entries(properties)
        .filter(([, prop]) => isFieldVisible(prop, formData, properties))
        .map(([key, prop]) => {
          const widget = prop['ui:widget'] as string | undefined;
          const ft = fieldTranslations?.[key];
          const title = ft?.title || prop.title || key;
          const desc = (ft?.description ?? prop.description) as string | undefined;
          const placeholder = (ft?.placeholder ?? prop.placeholder) as string | undefined;
          const enumNames = (ft?.enumNames && ft.enumNames.length > 0 ? ft.enumNames : prop.enumNames) as string[] | undefined;
          const val = formData[key] !== undefined ? formData[key] : prop.default;

          if (widget === 'action_button') {
            return (
              <ActionButtonField
                key={key}
                title={title}
                description={desc}
                options={prop['ui:options'] || {}}
                formData={formData}
                widgetContext={widgetContext}
              />
            );
          }

          if (widget === 'capability_instance_selector') {
            const cap = prop.target_capability;
            const matching = providers.filter((p) => !cap || p.plugin_type === cap);
            return (
              <FieldWrapper key={key} title={title} description={desc} required={required.has(key)}>
                <select
                  value={val || ''}
                  onChange={(e) => setField(key, e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
                >
                  <option value="">{t('dag.noneOption')}</option>
                  {matching.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} ({p.config?.model || p.plugin_subtype})
                    </option>
                  ))}
                </select>
              </FieldWrapper>
            );
          }

          if (widget === 'rag_kb_selector') {
            return (
              <FieldWrapper key={key} title={title} description={desc} required={required.has(key)}>
                <select
                  value={val || ''}
                  onChange={(e) => setField(key, e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
                >
                  <option value="">{t('dag.autoNoneOption')}</option>
                  {knowledgeBases.map((kb) => (
                    <option key={kb.id} value={kb.id}>
                      {kb.name} ({kb.chunk_count} chunks)
                    </option>
                  ))}
                </select>
              </FieldWrapper>
            );
          }

          if (widget === 'jinja_template') {
            return (
              <JinjaTemplateField
                key={key}
                title={title}
                description={desc}
                value={val || ''}
                onChange={(v) => setField(key, v)}
                options={prop['ui:options'] || {}}
                catalog={contextCatalog}
              />
            );
          }

          if (widget === 'progression_stages_editor') {
            return (
              <ProgressionStagesField
                key={key}
                title={title}
                description={desc}
                value={typeof val === 'string' ? val : JSON.stringify(val || [], null, 2)}
                onChange={(v) => setField(key, v)}
                onApplyPreset={(preset) => {
                  onChange({
                    ...formData,
                    [key]: JSON.stringify(preset.stages, null, 2),
                    evaluation_rules: preset.evaluation_rules,
                    default_advancement_mode: preset.default_advancement_mode,
                    goal_trigger_mode: preset.goal_trigger_mode,
                    advancement_threshold: preset.advancement_threshold,
                    allow_demotion: preset.allow_demotion,
                    demote_below_score: preset.demote_below_score,
                    allowed_question_types: preset.allowed_question_types,
                    ...(preset.enable_welcome_test !== undefined ? { enable_welcome_test: preset.enable_welcome_test } : {}),
                    ...(preset.welcome_test_question_count !== undefined
                      ? { welcome_test_question_count: preset.welcome_test_question_count }
                      : {}),
                    ...(preset.enable_step_plan !== undefined ? { enable_step_plan: preset.enable_step_plan } : {}),
                    ...(preset.steps_per_stage !== undefined ? { steps_per_stage: preset.steps_per_stage } : {}),
                    enable_teach_and_check_phases: Boolean(preset.enable_teach_and_check_phases),
                    ...(preset.teaching_subphases_per_step !== undefined
                      ? { teaching_subphases_per_step: preset.teaching_subphases_per_step }
                      : {}),
                    ...(preset.checking_style !== undefined ? { checking_style: preset.checking_style } : {}),
                    ...(preset.step_test_question_count !== undefined
                      ? { step_test_question_count: preset.step_test_question_count }
                      : {}),
                    ...(preset.test_question_count !== undefined
                      ? { test_question_count: preset.test_question_count }
                      : {}),
                    is_language_learning: Boolean(preset.is_language_learning),
                    planner_instructions: preset.planner_instructions ?? '',
                    exam_design_instructions: preset.exam_design_instructions ?? '',
                  });
                }}
              />
            );
          }

          if (widget === 'question_types_selector') {
            return (
              <QuestionTypesField
                key={key}
                title={title}
                description={desc}
                value={Array.isArray(val) ? val : []}
                onChange={(v) => setField(key, v)}
              />
            );
          }

          if (prop.type === 'boolean') {
            return (
              <label key={key} className="flex items-start gap-2.5 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={Boolean(val)}
                  onChange={(e) => setField(key, e.target.checked)}
                  className="mt-0.5 rounded border-slate-600 bg-slate-900 text-indigo-500 focus:ring-indigo-500"
                />
                <div>
                  <div className="text-xs font-medium text-slate-200">{title}</div>
                  {desc && <div className="text-[11px] text-slate-400 mt-0.5">{desc}</div>}
                </div>
              </label>
            );
          }

          if (Array.isArray(prop.enum)) {
            const labels: string[] = enumNames || prop.enum;
            return (
              <FieldWrapper key={key} title={title} description={desc} required={required.has(key)}>
                <select
                  value={val ?? ''}
                  onChange={(e) => setField(key, e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
                >
                  {prop.enum.map((opt: any, i: number) => (
                    <option key={String(opt)} value={opt}>
                      {labels[i] ?? opt}
                    </option>
                  ))}
                </select>
              </FieldWrapper>
            );
          }

          if (widget === 'textarea') {
            const rows = prop['ui:options']?.rows || 4;
            const mono = prop['ui:options']?.monospace;
            return (
              <FieldWrapper key={key} title={title} description={desc} required={required.has(key)}>
                <textarea
                  rows={rows}
                  value={val ?? ''}
                  placeholder={placeholder}
                  onChange={(e) => setField(key, e.target.value)}
                  className={`w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none ${
                    mono ? 'font-mono' : ''
                  }`}
                />
              </FieldWrapper>
            );
          }

          if (prop.type === 'integer' || prop.type === 'number') {
            return (
              <FieldWrapper key={key} title={title} description={desc} required={required.has(key)}>
                <input
                  type="number"
                  step={prop.type === 'integer' ? 1 : 'any'}
                  min={prop.minimum}
                  max={prop.maximum}
                  value={val ?? ''}
                  onChange={(e) => {
                    const raw = e.target.value;
                    if (raw === '') setField(key, undefined);
                    else setField(key, prop.type === 'integer' ? parseInt(raw, 10) : parseFloat(raw));
                  }}
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
                />
              </FieldWrapper>
            );
          }

          return (
            <FieldWrapper key={key} title={title} description={desc} required={required.has(key)}>
              <input
                type={widget === 'password' ? 'password' : 'text'}
                value={val ?? ''}
                placeholder={prop.placeholder}
                onChange={(e) => setField(key, e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 focus:border-indigo-500 focus:outline-none"
              />
            </FieldWrapper>
          );
        })}
    </div>
  );
};

