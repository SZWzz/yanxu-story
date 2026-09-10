/*
 * Stable-ID picker for StoryIDE association fields.
 *
 * It intentionally uses native input/select controls so keyboard navigation,
 * IME composition and the StoryIDE theme continue to work without a
 * second component library. The selected value is always an entity ID.
 */
(function () {
    class StoryEntityPicker extends HTMLElement {
        static get observedAttributes() {
            return ['project-id', 'value', 'kind', 'status', 'label', 'placeholder'];
        }

        constructor() {
            super();
            this.options = [];
            this._requestId = 0;
            this._searchTimer = null;
        }

        connectedCallback() {
            this._renderShell();
            this._bindControls();
            this._onLocaleChanged = () => {
                const selected = this._select?.value || this.getAttribute('value') || '';
                this._renderShell();
                this._bindControls();
                this._renderOptions(this.getAttribute('project-id'), '', selected);
            };
            window.addEventListener('storyide-locale-changed', this._onLocaleChanged);
            this._loadOptions();
        }

        attributeChangedCallback(name, oldValue, newValue) {
            if (!this._select || oldValue === newValue) return;
            if (name === 'value') {
                this._select.value = newValue || '';
            } else if (name === 'label' || name === 'placeholder') {
                this._renderShell();
                this._bindControls();
            } else {
                this._loadOptions();
            }
        }

        _bindControls() {
            this._input.addEventListener('input', () => {
                clearTimeout(this._searchTimer);
                this._searchTimer = setTimeout(() => this._loadOptions(), 150);
            });
            this._select.addEventListener('change', () => {
                this.setAttribute('value', this._select.value);
                this.dispatchEvent(new CustomEvent('story-entity-picker-change', {
                    bubbles: true,
                    detail: {
                        id: this._select.value || '',
                        option: this.options.find(option => option.id === this._select.value) || null,
                    },
                }));
            });
        }

        _renderShell() {
            const label = this.getAttribute('label') || this._translate('story.setting', 'Story setting');
            const placeholder = this.getAttribute('placeholder') || this._translate('story.choose_setting', 'Choose a setting…');
            const searchPlaceholder = this._translate('story.search_setting', `Search ${label.toLowerCase()}`, { label });
            this.innerHTML = `
                <label class="block space-y-1">
                    <span class="sr-only">${this._escape(label)}</span>
                    <input type="search" class="story-entity-picker-query w-full rounded px-2 py-2 text-sm"
                        style="background: var(--bg-primary); color: var(--text-primary); border: 1px solid var(--border-primary);"
                        placeholder="${this._escape(searchPlaceholder)}"
                        aria-label="${this._escape(searchPlaceholder)}">
                    <select class="story-entity-picker-select w-full rounded px-2 py-2 text-sm"
                        style="background: var(--bg-primary); color: var(--text-primary); border: 1px solid var(--border-primary);"
                        aria-label="${this._escape(label)}">
                        <option value="">${this._escape(placeholder)}</option>
                    </select>
                </label>
            `;
            this._input = this.querySelector('.story-entity-picker-query');
            this._select = this.querySelector('.story-entity-picker-select');
            this._select.value = this.getAttribute('value') || '';
        }

        async _loadOptions() {
            if (!this._select || !this.isConnected) return;
            const requestId = ++this._requestId;
            const params = new URLSearchParams();
            const query = this._input.value.trim();
            const projectId = this.getAttribute('project-id');
            const kind = this.getAttribute('kind');
            const status = this.getAttribute('status') || 'active';
            if (!projectId) {
                this.options = [];
                this._renderOptions('', this._translate('story.waiting_project', 'Waiting for project context…'));
                return;
            }
            if (projectId) params.set('project_id', projectId);
            if (query) params.set('q', query);
            if (kind) params.set('kind', kind);
            if (status) params.set('status', status);
            params.set('limit', '50');
            this._select.disabled = true;
            const requestUrl = `/api/story/entities?${params.toString()}`;
            const requests = window.__storyideEntityRequests || (window.__storyideEntityRequests = {});
            try {
                let request = requests[requestUrl];
                if (!request) {
                    const responseRequest = fetch(requestUrl).then(async response => {
                        if (!response.ok) throw new Error(`Entity search failed (${response.status})`);
                        return response.json();
                    });
                    const trackedRequest = responseRequest.finally(() => {
                        if (requests[requestUrl] === trackedRequest) delete requests[requestUrl];
                    });
                    request = trackedRequest;
                    requests[requestUrl] = trackedRequest;
                }
                const payload = await request;
                if (requestId !== this._requestId) return;
                this.options = payload.options || [];
                this._renderOptions(projectId);
            } catch (error) {
                if (requestId !== this._requestId) return;
                this.options = [];
                this._renderOptions(projectId, error.message);
                this.dispatchEvent(new CustomEvent('story-entity-picker-error', {
                    bubbles: true,
                    detail: { message: error.message },
                }));
            } finally {
                if (requestId === this._requestId) this._select.disabled = false;
            }
        }

        refreshOptions() {
            clearTimeout(this._searchTimer);
            this._loadOptions();
        }

        disconnectedCallback() {
            clearTimeout(this._searchTimer);
            this._requestId += 1;
            if (this._onLocaleChanged) {
                window.removeEventListener('storyide-locale-changed', this._onLocaleChanged);
            }
        }

        _renderOptions(projectId, errorMessage = '', selectedValue = null) {
            const selected = selectedValue ?? (this.getAttribute('value') || this._select.value || '');
            const placeholder = this.getAttribute('placeholder') || this._translate('story.choose_setting', 'Choose a setting…');
            this._select.innerHTML = '';
            const first = document.createElement('option');
            first.value = '';
            first.textContent = errorMessage || (this.options.length ? placeholder : this._translate('story.no_matching_settings', 'No matching settings'));
            this._select.appendChild(first);
            this.options.forEach(option => {
                if (projectId && option.project_id !== projectId) return;
                const item = document.createElement('option');
                item.value = option.id;
                const kindLabel = this._translate(`story.kind_${option.kind}`, option.kind);
                item.textContent = `${option.label} · ${kindLabel}`;
                item.title = [option.aliases?.join(', '), option.definition].filter(Boolean).join(' · ');
                this._select.appendChild(item);
            });
            this._select.value = selected;
        }

        _escape(value) {
            return String(value).replace(/[&<>"']/g, character => ({
                '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
            }[character]));
        }

        _translate(key, fallback, params = {}) {
            for (const translations of [window.__preloadedTranslations, window.__fallbackTranslations]) {
                const value = key.split('.').reduce((current, part) => current?.[part], translations);
                if (typeof value === 'string') {
                    return value.replace(/\{\{(\w+)\}\}/g, (_, name) => params[name] ?? `{{${name}}}`);
                }
            }
            return fallback;
        }
    }

    if (!customElements.get('story-entity-picker')) {
        customElements.define('story-entity-picker', StoryEntityPicker);
    }
})();
