import { authorErrorDetail } from '../../lib/authorLabels';
import { useEffect, useState } from 'react';

import { Button } from '../../components/ui/Button';
import { Switch } from '../../components/ui/Switch';
import {
  fetchPluginSettings,
  savePluginSettings,
  type PluginSettingsProperty,
  type PluginSettingsSchema,
} from '../../services/plugins';

interface Props {
  pluginId: string;
  pluginName: string;
  schema: PluginSettingsSchema;
  /** Omitted when the form is embedded in a settings slot rather than a row. */
  onClose?: () => void;
  /** Save boolean switches as soon as they are toggled (plugin pages). */
  autoSave?: boolean;
}

function defaultValue(property: PluginSettingsProperty): unknown {
  if (property.default !== undefined) return property.default;
  if (property.type === 'boolean') return false;
  if (property.type === 'number' || property.type === 'integer') return 0;
  return '';
}

/**
 * A JSON-Schema-driven settings form for one plugin.
 *
 * Only object/string/number/boolean/enum properties are rendered; the server still
 * validates the whole document, so this form is a convenience, not the boundary.
 */
export function PluginSettingsForm({ pluginId, pluginName, schema, onClose, autoSave = false }: Props) {
  const properties = schema.properties ?? {};
  const names = Object.keys(properties);
  const [values, setValues] = useState<Record<string, unknown>>({});
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    setLoading(true);
    void fetchPluginSettings(pluginId).then((result) => {
      if (!live) return;
      setLoading(false);
      if (result.kind === 'ok') {
        const next: Record<string, unknown> = {};
        for (const [name, property] of Object.entries(properties)) {
          next[name] = result.values[name] ?? defaultValue(property);
        }
        setValues(next);
        return;
      }
      if (result.kind === 'unauthorized') {
        setError('登录状态已失效，请重新登录。');
        return;
      }
      setError(authorErrorDetail(result.detail));
    });
    return () => {
      live = false;
    };
    // `properties` is derived from the same schema object for the lifetime of this form.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pluginId]);

  const update = (name: string, value: unknown) => {
    setValues((current) => ({ ...current, [name]: value }));
    setNotice(null);
  };

  const persist = async (nextValues: Record<string, unknown>) => {
    setSaving(true);
    setError(null);
    setNotice(null);
    const result = await savePluginSettings(pluginId, nextValues);
    setSaving(false);
    if (result.kind === 'ok') {
      setValues(result.values);
      setNotice('已保存');
      // A saved setting can change what a plugin injects into host pages.
      window.dispatchEvent(new Event('storyide:plugins-changed'));
      return;
    }
    if (result.kind === 'unauthorized') {
      setError('登录状态已失效，请重新登录。');
      return;
    }
    setError(authorErrorDetail(result.detail));
  };
  const save = () => void persist(values);
  const showSave = !autoSave || names.some((name) => properties[name].type !== 'boolean');

  return (
    <section
      aria-label={`${pluginName} 设置`}
      data-testid="plugin-settings-form"
      className="space-y-3 rounded-control bg-inset px-3 py-3"
    >
      {loading ? (
        <p role="status" className="text-ui text-ink-2">正在读取设置…</p>
      ) : names.length === 0 ? (
        <p className="text-ui text-ink-2">这个插件没有可配置项。</p>
      ) : (
        <div className="space-y-3">
          {names.map((name) => {
            const property = properties[name];
            const label = property.title?.trim() || name;
            const value = values[name];
            if (property.type === 'boolean') {
              return (
                <div key={name} className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <span className="block text-ui font-medium text-ink">{label}</span>
                    {property.description ? (
                      <span className="block text-meta text-ink-3">{property.description}</span>
                    ) : null}
                  </div>
                  <Switch
                    checked={Boolean(value)}
                    label={label}
                    disabled={saving || loading}
                    onChange={(next) => {
                      const nextValues = { ...values, [name]: next };
                      update(name, next);
                      if (autoSave) void persist(nextValues);
                    }}
                  />
                </div>
              );
            }
            return (
              <label key={name} className="block space-y-1">
                <span className="block text-ui font-medium text-ink">{label}</span>
                {property.description ? (
                  <span className="block text-meta text-ink-3">{property.description}</span>
                ) : null}
                {property.enum ? (
                  <select
                    aria-label={label}
                    className="w-full rounded-control border border-line bg-surface px-2 py-1.5 text-ui text-ink"
                    value={String(value ?? '')}
                    onChange={(event) => update(name, event.target.value)}
                  >
                    {property.enum.map((option) => (
                      <option key={String(option)} value={String(option)}>{String(option)}</option>
                    ))}
                  </select>
                ) : property.type === 'number' || property.type === 'integer' ? (
                  <input
                    type="number"
                    aria-label={label}
                    className="w-full rounded-control border border-line bg-surface px-2 py-1.5 text-ui text-ink"
                    min={property.minimum}
                    max={property.maximum}
                    value={typeof value === 'number' ? value : 0}
                    onChange={(event) => {
                      const parsed = event.target.value === '' ? 0 : Number(event.target.value);
                      update(name, property.type === 'integer' ? Math.trunc(parsed) : parsed);
                    }}
                  />
                ) : (
                  <input
                    type="text"
                    aria-label={label}
                    className="w-full rounded-control border border-line bg-surface px-2 py-1.5 text-ui text-ink"
                    value={String(value ?? '')}
                    onChange={(event) => update(name, event.target.value)}
                  />
                )}
              </label>
            );
          })}
        </div>
      )}

      {notice ? <p role="status" className="text-meta text-green">{notice}</p> : null}
      {error ? <p role="alert" className="text-meta text-red">{error}</p> : null}

      {showSave || onClose ? (
        <div className="flex flex-wrap items-center gap-2">
          {showSave ? (
            <Button size="xs" variant="accent" disabled={saving || loading} onClick={save}>
              {saving ? '正在保存…' : '保存'}
            </Button>
          ) : null}
          {onClose ? <Button size="xs" variant="quiet" onClick={onClose}>收起</Button> : null}
        </div>
      ) : null}
    </section>
  );
}
