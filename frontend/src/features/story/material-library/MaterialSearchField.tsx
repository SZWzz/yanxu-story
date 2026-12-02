import { useEffect, useRef, useState } from 'react';
import { Search } from 'iconoir-react';

import { ProjectTextField } from '../../../components/forms/ProjectTextField';
import { Button } from '../../../components/ui/Button';

/** Keep the query visible; debounce server searches and wait for Chinese IME composition. */
export function MaterialSearchField({ value, onSearch }: {
  value: string;
  onSearch: (query: string) => void;
}) {
  const [query, setQuery] = useState(value);
  const [composing, setComposing] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  useEffect(() => { setQuery(value); }, [value]);
  useEffect(() => {
    if (composing || query === value) return;
    const timer = window.setTimeout(() => onSearch(query), 250);
    return () => window.clearTimeout(timer);
  }, [query, value, composing, onSearch]);

  return (
    <div
      role="search"
      aria-label="查找故事资料"
      className="flex shrink-0 items-center gap-2"
      onCompositionStart={() => setComposing(true)}
      onCompositionEnd={() => setComposing(false)}
    >
      <Search className="size-4 shrink-0 text-ink-2" aria-hidden />
      <ProjectTextField
        id="story-entity-search"
        inputRef={inputRef}
        label="搜索设定"
        ariaLabel="搜索设定"
        labelClassName="sr-only"
        className="flex-1"
        value={query}
        placeholder="搜索名称、别名或简介"
        onChange={setQuery}
        onKeyDown={(event) => {
          if (event.nativeEvent.isComposing || composing) return;
          if (event.key === 'Enter') {
            event.preventDefault();
            onSearch(query);
          } else if (event.key === 'Escape' && query) {
            event.preventDefault();
            setQuery('');
            onSearch('');
          }
        }}
      />
      {query ? (
        <Button size="sm" variant="quiet" aria-label="清空资料搜索" onClick={() => {
          setQuery('');
          onSearch('');
          inputRef.current?.focus();
        }}>清空</Button>
      ) : null}
    </div>
  );
}
