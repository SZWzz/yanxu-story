/**
 * Shared searchable entity reference control.
 *
 * The picker owns display text, keyboard navigation and stale/error states;
 * callers receive stable IDs through onChange and never persist labels.
 */

export function normalizeEntityOptions(value) {
  if (Array.isArray(value)) return value;
  if (Array.isArray(value?.entities)) return value.entities;
  return [];
}

export function entityOptionLabel(option) {
  const aliases = Array.isArray(option?.aliases) && option.aliases.length
    ? ` · ${option.aliases.join("、")}`
    : "";
  const type = option?.type ? ` · ${option.type}` : "";
  return `${option?.label || option?.name || option?.id || "未命名"}${type}${aliases}`;
}

export class EntityPicker {
  constructor(root, { fetchOptions, types = [], placeholder = "搜索名称、别名或定义", onChange = () => {} } = {}) {
    if (!root) throw new Error("entity_picker_root_required");
    if (typeof fetchOptions !== "function") throw new Error("entity_picker_fetch_required");
    this.root = root;
    this.fetchOptions = fetchOptions;
    this.types = types;
    this.placeholder = placeholder;
    this.onChange = onChange;
    this.selected = null;
    this.options = [];
    this.activeIndex = -1;
    this.requestToken = 0;
    this.loading = false;
    this.hideTimer = null;
    this.renderShell();
  }

  renderShell() {
    this.root.classList.add("entity-picker");
    this.root.innerHTML = "";
    this.input = document.createElement("input");
    this.input.type = "search";
    this.input.placeholder = this.placeholder;
    this.input.autocomplete = "off";
    this.input.setAttribute("aria-autocomplete", "list");
    this.input.setAttribute("aria-expanded", "false");
    this.input.setAttribute("role", "combobox");
    this.menu = document.createElement("div");
    this.menu.className = "entity-picker-menu hidden";
    this.menu.setAttribute("role", "listbox");
    this.root.append(this.input, this.menu);
    this.input.addEventListener("focus", () => this.open());
    this.input.addEventListener("input", () => {
      const selectedLabel = this.selected?.label || this.selected?.name || this.selected?.id || "";
      if (this.selected && this.input.value !== selectedLabel) {
        this.selected = null;
        delete this.input.dataset.entityId;
        this.onChange(null);
      }
      this.refresh(this.input.value);
    });
    this.input.addEventListener("keydown", (event) => this.onKeyDown(event));
    this.input.addEventListener("blur", () => {
      this.hideTimer = setTimeout(() => this.close(), 140);
    });
    this.menu.addEventListener("mousedown", (event) => event.preventDefault());
  }

  open() {
    if (this.hideTimer) clearTimeout(this.hideTimer);
    this.menu.classList.remove("hidden");
    this.input.setAttribute("aria-expanded", "true");
    this.positionMenu();
    if (!this.options.length && !this.loading) this.refresh(this.input.value);
  }

  close() {
    this.menu.classList.add("hidden");
    this.input.setAttribute("aria-expanded", "false");
    this.activeIndex = -1;
  }

  positionMenu() {
    if (!this.menu || this.menu.classList.contains("hidden")) return;
    const rect = this.input.getBoundingClientRect();
    this.menu.style.left = `${Math.max(8, rect.left)}px`;
    this.menu.style.top = `${rect.bottom + 4}px`;
    this.menu.style.width = `${Math.max(220, rect.width)}px`;
  }

  async refresh(query = "") {
    const token = ++this.requestToken;
    this.loading = true;
    this.menu.classList.remove("hidden");
    this.input.setAttribute("aria-expanded", "true");
    this.positionMenu();
    this.menu.innerHTML = '<div class="entity-picker-state">正在搜索…</div>';
    try {
      const result = await this.fetchOptions(query, this.types);
      if (token !== this.requestToken) return;
      this.options = normalizeEntityOptions(result);
      this.activeIndex = -1;
      this.renderOptions();
    } catch (error) {
      if (token !== this.requestToken) return;
      this.options = [];
      this.menu.innerHTML = `<div class="entity-picker-state error">${escapeText(error.message || "搜索失败")}</div>`;
    } finally {
      if (token === this.requestToken) this.loading = false;
    }
  }

  renderOptions() {
    this.menu.innerHTML = "";
    if (!this.options.length) {
      this.menu.innerHTML = '<div class="entity-picker-state">没有匹配的实体</div>';
      return;
    }
    this.options.forEach((option, index) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "entity-picker-option";
      button.setAttribute("role", "option");
      button.dataset.index = String(index);
      button.innerHTML = `<span class="entity-picker-option-main"><b>${escapeText(option.label || option.name)}</b><small>${escapeText(option.type || "")}</small></span><span class="entity-picker-option-meta">${escapeText(option.aliases?.join("、") || option.definition || option.id)}</span>`;
      button.addEventListener("click", () => this.choose(option));
      this.menu.appendChild(button);
    });
    this.positionMenu();
  }

  onKeyDown(event) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!this.options.length) return;
      const delta = event.key === "ArrowDown" ? 1 : -1;
      this.activeIndex = (this.activeIndex + delta + this.options.length) % this.options.length;
      this.menu.querySelectorAll(".entity-picker-option").forEach((option, index) => {
        option.classList.toggle("active", index === this.activeIndex);
      });
      this.menu.querySelector(`[data-index="${this.activeIndex}"]`)?.scrollIntoView({ block: "nearest" });
      return;
    }
    if (event.key === "Enter" && this.activeIndex >= 0) {
      event.preventDefault();
      this.choose(this.options[this.activeIndex]);
      return;
    }
    if (event.key === "Escape") this.close();
  }

  choose(option) {
    this.selected = option;
    this.input.value = option.label || option.name || option.id;
    this.input.dataset.entityId = option.id;
    this.close();
    this.onChange(option);
  }

  clear() {
    this.selected = null;
    this.input.value = "";
    delete this.input.dataset.entityId;
    this.onChange(null);
  }

  value() {
    return this.selected?.id || this.input.dataset.entityId || null;
  }
}

function escapeText(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[char]));
}
