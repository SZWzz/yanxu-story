# pydantic-ai-slim 2.43.0

StoryIDE depends on `pydantic-ai-slim[openai]==2.43.0` for its opt-in Agent
Runtime. The package is distributed under the MIT License. The upstream
license text is available in the Pydantic AI repository at
<https://github.com/pydantic/pydantic-ai/blob/v2.43.0/LICENSE>.

The direct runtime dependencies resolved by the 2.43.0 distribution are:

- `anyio>=4.7.0`
- `genai-prices>=0.1.6`
- `griffelib>=2.0`
- `httpx2>=2.7`
- `opentelemetry-api>=1.28.0`
- `pydantic-graph==2.43.0`
- `pydantic>=2.12`
- `typing-inspection>=0.4.0`

The `openai` extra additionally requires `openai>=3.8.0` and
`tiktoken>=0.12.0`. These dependencies remain external packages and are not
vendored into StoryIDE.
