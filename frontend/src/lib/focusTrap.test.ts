import { beforeEach, describe, expect, it } from 'vitest';

import { focusableWithin, handleFocusTrapKey } from './focusTrap';

function mount(html: string): HTMLElement {
  document.body.innerHTML = html;
  return document.body.firstElementChild as HTMLElement;
}

const tab = (shiftKey = false) => ({ key: 'Tab', shiftKey });

beforeEach(() => {
  document.body.innerHTML = '';
});

describe('focusTrap', () => {
  it('只收真的能被 Tab 接到的元素', () => {
    const container = mount(`
      <div>
        <button id="a">a</button>
        <button id="b" disabled>b</button>
        <button id="c" aria-hidden="true">c</button>
        <input id="d" />
        <a id="e">没有 href</a>
        <a id="f" href="#x">有 href</a>
        <div id="g" tabindex="-1">不可 Tab</div>
        <div id="h" tabindex="0">可 Tab</div>
        <div hidden><button id="i">藏在 hidden 里</button></div>
      </div>
    `);
    expect(focusableWithin(container).map((element) => element.id)).toEqual(['a', 'd', 'f', 'h']);
  });

  it('在最后一个上按 Tab 回到第一个', () => {
    const container = mount('<div><button id="a">a</button><button id="b">b</button></div>');
    const last = container.querySelector<HTMLElement>('#b')!;
    last.focus();
    expect(handleFocusTrapKey(tab(), container, last)).toBe(true);
    expect(document.activeElement?.id).toBe('a');
  });

  it('在第一个上按 Shift+Tab 去最后一个', () => {
    const container = mount('<div><button id="a">a</button><button id="b">b</button></div>');
    const first = container.querySelector<HTMLElement>('#a')!;
    first.focus();
    expect(handleFocusTrapKey(tab(true), container, first)).toBe(true);
    expect(document.activeElement?.id).toBe('b');
  });

  it('焦点在容器外时，Tab 与 Shift+Tab 都拉回容器内', () => {
    const container = mount('<div><button id="a">a</button><button id="b">b</button></div>');
    const outside = document.createElement('button');
    document.body.appendChild(outside);
    outside.focus();
    expect(handleFocusTrapKey(tab(), container, outside)).toBe(true);
    expect(document.activeElement?.id).toBe('a');
    expect(handleFocusTrapKey(tab(true), container, outside)).toBe(true);
    expect(document.activeElement?.id).toBe('b');
  });

  it('中间位置不拦，交给浏览器', () => {
    const container = mount('<div><button id="a">a</button><button id="b">b</button><button id="c">c</button></div>');
    const middle = container.querySelector<HTMLElement>('#b')!;
    middle.focus();
    expect(handleFocusTrapKey(tab(), container, middle)).toBe(false);
    expect(handleFocusTrapKey(tab(true), container, middle)).toBe(false);
  });

  it('不是 Tab 键、没有容器、容器里没有可聚焦元素时都不处理', () => {
    const container = mount('<div><button id="a">a</button></div>');
    expect(handleFocusTrapKey({ key: 'Escape', shiftKey: false }, container)).toBe(false);
    expect(handleFocusTrapKey(tab(), null)).toBe(false);
    const empty = mount('<div><p>只有文字</p></div>');
    expect(handleFocusTrapKey(tab(), empty)).toBe(false);
  });
});
