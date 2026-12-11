import type { FieldTranslation, IOPortDecl, NodeManifest } from '../api/client';
import type { LocaleCode } from './index';

export function getLocalizedNodeName(
  node: NodeManifest | null | undefined,
  locale: LocaleCode,
  fallback = '',
): string {
  if (!node) return fallback;
  return node.i18n?.[locale]?.name || node.name || fallback;
}

export function getLocalizedNodeDescription(
  node: NodeManifest | null | undefined,
  locale: LocaleCode,
): string {
  if (!node) return '';
  return node.i18n?.[locale]?.description || node.description || '';
}

export function getLocalizedNodeCategory(
  node: NodeManifest | null | undefined,
  locale: LocaleCode,
): string {
  if (!node) return 'Utilities';
  return node.i18n?.[locale]?.ui_category || node.ui_category || 'Utilities';
}

export function getLocalizedPortLabel(
  node: NodeManifest | null | undefined,
  port: IOPortDecl,
  locale: LocaleCode,
): string {
  return node?.i18n?.[locale]?.ports?.[port.id] || port.label || port.id;
}

export function getLocalizedFieldTranslations(
  node: NodeManifest | null | undefined,
  locale: LocaleCode,
): Record<string, FieldTranslation> | undefined {
  return node?.i18n?.[locale]?.fields;
}
