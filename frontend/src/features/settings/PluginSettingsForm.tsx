import { authorErrorDetail } from '../../lib/authorLabels';
import { useEffect, useRef, useState } from 'react';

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
  onDirtyChange?: (dirty: boolean) => void;
  discardToken?: number;
}

function defaultValue(property: PluginSettingsProperty): unknown {
  if (property.default !== undefined) return property.default;
  if (property.type === 'boolean') return false;
  if (property.type === 'number' || property.type === 'integer') return 0;
  return '';
}

/** Keep unsupported fields intact. The server validates the complete settings document. */
export function PluginSettingsForm(props: Props) {
  return <PluginEditor key={JSON.stringify([props.pluginId, props.discardToken])} {...props} />;
}

function PluginEditor({ pluginId, pluginName, schema, onClose, autoSave, onDirtyChange }: Props) {
  const properties = schema.properties ?? {};
  const names = Object.keys(properties);
  const immediate = autoSave && names.length > 0 && names.every(name => properties[name].type === 'boolean');
  const [saved, setSaved] = useState<Record<string, unknown> | null>(null);
  const [edits, setEdits] = useState<Record<string, unknown>>({});
  const [loading, setLoading] = useState(true);
  const [reload, setReload] = useState(0);
  const [needsRead, setNeedsRead] = useState(false);
  const [saving, setSaving] = useState(false);
  const [confirmClose, setConfirmClose] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const dirty = Object.keys(edits).length > 0;
  const blocked = loading || saving || needsRead || !saved;
  const values = { ...saved, ...edits };
  const report = useRef(onDirtyChange);

  useEffect(() => {
    report.current = onDirtyChange;
    onDirtyChange?.(dirty);
  }, [dirty, onDirtyChange]);
  useEffect(() => () => report.current?.(false), []);

  useEffect(() => {
    let live = true;
    void fetchPluginSettings(pluginId).then((result) => {
      if (!live) return;
      setLoading(false);
      if (result.kind === 'ok') {
        setSaved(result.values);
        setEdits({});
        setNeedsRead(false);
        if (reload) setNotice('已重新读取插件设置，请核对当前值。');
      } else {
        setNeedsRead(true);
        setError(result.kind === 'unauthorized' ? '登录状态已失效，请重新登录。' : authorErrorDetail(result.detail));
      }
    });
    return () => { live = false; };
  }, [pluginId, reload]);

  const update = (name: string, value: unknown) => {
    if (blocked) return;
    setEdits(current => {
      const next = { ...current, [name]: value };
      if (value === (saved?.[name] ?? defaultValue(properties[name]))) delete next[name];
      return next;
    });
    setNotice(null);
    setError(null);
    setConfirmClose(false);
  };

  const persist = async (next: Record<string, unknown>) => {
    if (blocked) return;
    const body = { ...next };
    for (const name of Object.keys(edits)) {
      const property = properties[name];
      if (property.type !== 'integer' && property.type !== 'number') continue;
      const value = body[name];
      const number = Number(value);
      if (value === '' || !Number.isFinite(number) || (property.type === 'integer' && !Number.isInteger(number))
        || (property.minimum !== undefined && number < property.minimum)
        || (property.maximum !== undefined && number > property.maximum)) {
        setError('请检查“' + (property.title || name) + '”的数值和范围。');
        return;
      }
      body[name] = number;
    }
    setSaving(true);
    setConfirmClose(false);
    setError(null);
    setNotice(null);
    const result = await savePluginSettings(pluginId, body);
    setSaving(false);
    if (result.kind === 'ok') {
      setSaved(result.values);
      setEdits({});
      setNotice('已保存');
      window.dispatchEvent(new Event('storyide:plugins-changed'));
    } else if (result.kind === 'unknown') {
      setNeedsRead(true);
      setError('保存结果未确认。请重新读取插件设置核对，未保存的输入会清空。');
    } else {
      if (immediate) setEdits({});
      setError(result.kind === 'unauthorized' ? '登录状态已失效，请重新登录。' : authorErrorDetail(result.detail));
    }
  };

  const showSave = !immediate && names.length > 0 && !!saved;

  return (
    <section
      aria-label={`${pluginName} 设置`}
      data-testid="plugin-settings-form"
      className="space-y-3 rounded-control bg-inset px-3 py-3"
    >
      {loading ? (
        <p role="status" className="text-ui text-ink-2">正在读取设置…</p>
      ) : !saved ? null : names.length === 0 ? (
        <p className="text-ui text-ink-2">这个插件没有可配置项。</p>
      ) : (
        <div className="space-y-3">
          {names.map((name) => {
            const property = properties[name];
            const label = property.title?.trim() || name;
            const value = values[name] ?? defaultValue(property);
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
                    disabled={blocked}
                    onChange={(next) => {
                      const nextValues = { ...values, [name]: next };
                      update(name, next);
                      if (immediate) void persist(nextValues);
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
                    disabled={blocked}
                    aria-label={label}
                    className="w-full rounded-control border border-line bg-surface px-2 py-1.5 text-ui text-ink"
                    value={String(value ?? '')}
                    onChange={event => {
                      const option = property.enum?.find(item => String(item) === event.target.value);
                      if (option !== undefined) update(name, option);
                    }}
                  >
                    {property.enum.map((option) => (
                      <option key={String(option)} value={String(option)}>{String(option)}</option>
                    ))}
                  </select>
                ) : property.type === 'number' || property.type === 'integer' ? (
                  <input
                    disabled={blocked}
                    type="number"
                    aria-label={label}
                    className="w-full rounded-control border border-line bg-surface px-2 py-1.5 text-ui text-ink"
                    min={property.minimum}
                    max={property.maximum}
                    step={property.type === 'integer' ? 1 : 'any'}
                    value={String(value)}
                    onChange={event => update(name, event.target.value)}
                  />
                ) : (
                  <input
                    disabled={blocked}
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

      {needsRead && !loading ? (
        <Button size="sm" onClick={() => {
          setLoading(true);
          setConfirmClose(false);
          setError(null);
          setReload(n => n + 1);
        }}>重新读取插件设置</Button>
      ) : null}

      {showSave || onClose ? (
        <div className="flex flex-wrap items-center gap-2">
          {showSave ? (
            <Button size="xs" variant="accent" disabled={blocked} onClick={() => void persist(values)}>
              {saving ? '正在保存…' : '保存'}
            </Button>
          ) : null}
          {onClose && (confirmClose ? (
            <>
              <span className="text-meta text-ink-2">收起会放弃本次修改。</span>
              <Button size="xs" variant="quiet" onClick={() => setConfirmClose(false)}>继续编辑</Button>
              <Button size="xs" variant="secondary" onClick={onClose}>放弃并收起</Button>
            </>
          ) : (
            <Button size="xs" variant="quiet" disabled={saving} onClick={() => dirty ? setConfirmClose(true) : onClose()}>收起</Button>
          ))}
        </div>
      ) : null}
    </section>
  );
}
