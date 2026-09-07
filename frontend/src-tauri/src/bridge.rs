//! Typed IPC operation boundary.
//!
//! The WebView never receives the bearer token or an arbitrary URL.  It sends
//! one of the fixed operation names below; Rust maps that name to the local
//! engine endpoint and adds the in-memory token before making the request.

use std::io::{Read, Write};
use std::net::{Shutdown, TcpStream};
use std::time::Duration;

use serde_json::{json, Value};

use crate::engine::{token_and_endpoint, EngineState};

#[derive(Debug, Clone, serde::Serialize, serde::Deserialize)]
pub struct ProtocolRequest {
    pub operation: String,
    #[serde(default)]
    pub payload: Value,
}

fn string(payload: &Value, key: &str) -> Result<String, String> {
    payload
        .get(key)
        .and_then(Value::as_str)
        .map(ToOwned::to_owned)
        .ok_or_else(|| format!("{key} is required"))
}

fn query_value(value: &str) -> String {
    value
        .bytes()
        .map(|byte| match byte {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
                (byte as char).to_string()
            }
            _ => format!("%{byte:02X}"),
        })
        .collect()
}

fn route(request: &ProtocolRequest) -> Result<(&'static str, String, Option<String>), String> {
    let payload = &request.payload;
    let route = match request.operation.as_str() {
        "project.get" => ("GET", "/api/v1/project".to_string(), None),
        "workspace.health" => ("GET", "/api/v1/health".to_string(), None),
        "setup.get" => ("GET", "/api/v1/setup".to_string(), None),
        "setup.update" => (
            "PUT",
            "/api/v1/setup".to_string(),
            Some(payload.to_string()),
        ),
        "templates.list" => ("GET", "/api/v1/templates".to_string(), None),
        "entity.create" => (
            "POST",
            "/api/v1/entities".to_string(),
            Some(payload.to_string()),
        ),
        "relation.create" => (
            "POST",
            "/api/v1/relations".to_string(),
            Some(payload.to_string()),
        ),
        "fact.create" => (
            "POST",
            "/api/v1/facts".to_string(),
            Some(payload.to_string()),
        ),
        "card_set.create" => (
            "POST",
            "/api/v1/card-sets".to_string(),
            Some(payload.to_string()),
        ),
        "card_set.get" => (
            "GET",
            format!(
                "/api/v1/card-sets/{}",
                query_value(&string(payload, "card_set_id")?)
            ),
            None,
        ),
        "card.lock" => (
            "POST",
            format!(
                "/api/v1/card-sets/{}/cards/{}/lock",
                query_value(&string(payload, "card_set_id")?),
                query_value(&string(payload, "card_id")?)
            ),
            Some(payload.to_string()),
        ),
        "card.replace" => (
            "POST",
            format!(
                "/api/v1/card-sets/{}/cards/{}/replace",
                query_value(&string(payload, "card_set_id")?),
                query_value(&string(payload, "card_id")?)
            ),
            Some(payload.to_string()),
        ),
        "narrative.session.create" => (
            "POST",
            "/api/v1/narrative/sessions".to_string(),
            Some(payload.to_string()),
        ),
        "narrative.session.get" => (
            "GET",
            format!(
                "/api/v1/narrative/sessions/{}",
                query_value(&string(payload, "generation_id")?)
            ),
            None,
        ),
        "narrative.directions.generate" => (
            "POST",
            format!(
                "/api/v1/narrative/sessions/{}/directions",
                query_value(&string(payload, "generation_id")?)
            ),
            Some(payload.to_string()),
        ),
        "narrative.direction.decide" => (
            "POST",
            format!(
                "/api/v1/narrative/sessions/{}/decision",
                query_value(&string(payload, "generation_id")?)
            ),
            Some(payload.to_string()),
        ),
        "narrative.outline.generate" => (
            "POST",
            format!(
                "/api/v1/narrative/sessions/{}/outline",
                query_value(&string(payload, "generation_id")?)
            ),
            Some(payload.to_string()),
        ),
        "narrative.draft.generate" => (
            "POST",
            format!(
                "/api/v1/narrative/sessions/{}/draft",
                query_value(&string(payload, "generation_id")?)
            ),
            Some(payload.to_string()),
        ),
        "narrative.audit.generate" => (
            "POST",
            format!(
                "/api/v1/narrative/sessions/{}/audit",
                query_value(&string(payload, "generation_id")?)
            ),
            Some(payload.to_string()),
        ),
        "narrative.draft.apply" => (
            "POST",
            format!(
                "/api/v1/narrative/drafts/{}/apply",
                query_value(&string(payload, "draft_run_id")?)
            ),
            Some(payload.to_string()),
        ),
        "import.preview" => (
            "POST",
            "/api/v1/imports/preview".to_string(),
            Some(payload.to_string()),
        ),
        "import.get" => (
            "GET",
            format!(
                "/api/v1/imports/{}",
                query_value(&string(payload, "import_id")?)
            ),
            None,
        ),
        "import.apply" => (
            "POST",
            format!(
                "/api/v1/imports/{}/apply",
                query_value(&string(payload, "import_id")?)
            ),
            Some(payload.to_string()),
        ),
        "settings.get" => ("GET", "/api/v1/settings/model".to_string(), None),
        "settings.update" => (
            "PUT",
            "/api/v1/settings/model".to_string(),
            Some(payload.to_string()),
        ),
        "settings.test" => (
            "POST",
            "/api/v1/settings/model/test".to_string(),
            Some(payload.to_string()),
        ),
        "rag.settings.get" => ("GET", "/api/v1/settings/rag".to_string(), None),
        "rag.settings.update" => (
            "PUT",
            "/api/v1/settings/rag".to_string(),
            Some(payload.to_string()),
        ),
        "rag.settings.test" => (
            "POST",
            "/api/v1/settings/rag/test".to_string(),
            Some(payload.to_string()),
        ),
        "rag.settings.reranker.test" => (
            "POST",
            "/api/v1/settings/rag/reranker/test".to_string(),
            Some(payload.to_string()),
        ),
        "rag.index.status" => ("GET", "/api/v1/rag/index".to_string(), None),
        "rag.index.rebuild" => (
            "POST",
            "/api/v1/rag/index/rebuild".to_string(),
            Some(payload.to_string()),
        ),
        "chapters.list" => ("GET", "/api/v1/chapters".to_string(), None),
        "chapters.create" => (
            "POST",
            "/api/v1/chapters".to_string(),
            Some(payload.to_string()),
        ),
        "chapter.get" => (
            "GET",
            format!(
                "/api/v1/chapters/{}",
                query_value(&string(payload, "chapter_id")?)
            ),
            None,
        ),
        "chapter.save" => (
            "PUT",
            format!(
                "/api/v1/chapters/{}",
                query_value(&string(payload, "chapter_id")?)
            ),
            Some(payload.to_string()),
        ),
        "contract.get" => (
            "GET",
            format!(
                "/api/v1/chapters/{}/contract",
                query_value(&string(payload, "chapter_id")?)
            ),
            None,
        ),
        "contract.save" => (
            "PUT",
            format!(
                "/api/v1/chapters/{}/contract",
                query_value(&string(payload, "chapter_id")?)
            ),
            Some(payload.to_string()),
        ),
        "entity-types.list" => ("GET", "/api/v1/entity-types".to_string(), None),
        "entities.list" => {
            let mut path = "/api/v1/entities".to_string();
            for key in ["query", "types", "status", "limit", "cursor"] {
                if let Some(value) = payload.get(key) {
                    path.push_str(if path.contains('?') { "&" } else { "?" });
                    path.push_str(&format!(
                        "{key}={}",
                        query_value(&value.to_string().trim_matches('"'))
                    ));
                }
            }
            ("GET", path, None)
        }
        "entity.get" => (
            "GET",
            format!(
                "/api/v1/entities/{}",
                query_value(&string(payload, "entity_id")?)
            ),
            None,
        ),
        "entity.update" => (
            "PATCH",
            format!(
                "/api/v1/entities/{}",
                query_value(&string(payload, "entity_id")?)
            ),
            Some(payload.to_string()),
        ),
        "relations.list" => {
            let mut path = "/api/v1/relations".to_string();
            for key in ["from_id", "to_id", "types", "revision"] {
                if let Some(value) = payload.get(key) {
                    path.push_str(if path.contains('?') { "&" } else { "?" });
                    path.push_str(&format!(
                        "{key}={}",
                        query_value(&value.to_string().trim_matches('"'))
                    ));
                }
            }
            ("GET", path, None)
        }
        "story-settings.validate" => (
            "POST",
            "/api/v1/story-settings/validate".to_string(),
            Some(payload.to_string()),
        ),
        "story-settings.analyses" => ("GET", "/api/v1/story-settings/analyses".to_string(), None),
        "story-settings.analyze" => (
            "POST",
            "/api/v1/story-settings/analyses".to_string(),
            Some(payload.to_string()),
        ),
        "search" => {
            let mut path = format!("/api/v1/search?q={}", query_value(&string(payload, "q")?));
            for key in ["chapter_id", "scope", "limit"] {
                if let Some(value) = payload.get(key) {
                    path.push_str(&format!(
                        "&{key}={}",
                        query_value(&value.to_string().trim_matches('"'))
                    ));
                }
            }
            ("GET", path, None)
        }
        "graph" => {
            let mut path = "/api/v1/graph".to_string();
            for key in ["chapter_id", "focus_id", "hops", "limit"] {
                if let Some(value) = payload.get(key) {
                    path.push_str(if path.contains('?') { "&" } else { "?" });
                    path.push_str(&format!(
                        "{key}={}",
                        query_value(&value.to_string().trim_matches('"'))
                    ));
                }
            }
            ("GET", path, None)
        }
        "threads.list" => ("GET", "/api/v1/threads".to_string(), None),
        "threads.create" => (
            "POST",
            "/api/v1/threads".to_string(),
            Some(payload.to_string()),
        ),
        "proposals.list" => ("GET", "/api/v1/proposals".to_string(), None),
        "proposals.create" => (
            "POST",
            "/api/v1/proposals".to_string(),
            Some(payload.to_string()),
        ),
        "proposal.reject" => (
            "POST",
            format!(
                "/api/v1/proposals/{}/reject",
                query_value(&string(payload, "proposal_id")?)
            ),
            Some(payload.to_string()),
        ),
        "candidates.list" => ("GET", "/api/v1/candidates".to_string(), None),
        "candidates.create" => (
            "POST",
            "/api/v1/candidates".to_string(),
            Some(payload.to_string()),
        ),
        "candidate.apply" => (
            "POST",
            format!(
                "/api/v1/candidates/{}/apply",
                query_value(&string(payload, "candidate_id")?)
            ),
            Some(payload.to_string()),
        ),
        "candidate.reject" => (
            "POST",
            format!(
                "/api/v1/candidates/{}/reject",
                query_value(&string(payload, "candidate_id")?)
            ),
            Some(payload.to_string()),
        ),
        "audit.create" => (
            "POST",
            "/api/v1/audits".to_string(),
            Some(payload.to_string()),
        ),
        "audit.get" => (
            "GET",
            format!(
                "/api/v1/audits/{}",
                query_value(&string(payload, "audit_id")?)
            ),
            None,
        ),
        "finding.waive" => (
            "POST",
            format!(
                "/api/v1/findings/{}/waivers",
                query_value(&string(payload, "finding_id")?)
            ),
            Some(payload.to_string()),
        ),
        "commit.create" => (
            "POST",
            "/api/v1/commits".to_string(),
            Some(payload.to_string()),
        ),
        "versions.list" => ("GET", "/api/v1/versions".to_string(), None),
        "version.diff" => (
            "GET",
            format!(
                "/api/v1/versions/{}/diff",
                query_value(&string(payload, "version_id")?)
            ),
            None,
        ),
        "version.restore" => (
            "POST",
            format!(
                "/api/v1/versions/{}/restore",
                query_value(&string(payload, "version_id")?)
            ),
            Some(payload.to_string()),
        ),
        "export.create" => (
            "POST",
            "/api/v1/exports".to_string(),
            Some(payload.to_string()),
        ),
        "backup.create" => (
            "POST",
            "/api/v1/exports".to_string(),
            Some(json!({"kind": "backup"}).to_string()),
        ),
        "backup.restore" => (
            "POST",
            "/api/v1/backups/restore".to_string(),
            Some(payload.to_string()),
        ),
        "artifact.get" => (
            "GET",
            format!(
                "/api/v1/artifacts/{}/meta",
                query_value(&string(payload, "artifact_id")?)
            ),
            None,
        ),
        "artifact.download" => (
            "GET",
            format!(
                "/api/v1/artifacts/{}",
                query_value(&string(payload, "artifact_id")?)
            ),
            None,
        ),
        "entity.references" => {
            let entity_id = query_value(&string(payload, "entity_id")?);
            let revision = payload
                .get("chapter_revision_id")
                .and_then(Value::as_str)
                .map(query_value);
            let path = match revision {
                Some(value) => {
                    format!("/api/v1/entities/{entity_id}/references?chapter_revision_id={value}")
                }
                None => format!("/api/v1/entities/{entity_id}/references"),
            };
            ("GET", path, None)
        }
        "job.create" => (
            "POST",
            "/api/v1/jobs".to_string(),
            Some(payload.to_string()),
        ),
        "job.get" => (
            "GET",
            format!("/api/v1/jobs/{}", query_value(&string(payload, "job_id")?)),
            None,
        ),
        "job.events" => {
            let after = match payload.get("after") {
                None => "0".to_string(),
                Some(value) => value
                    .as_u64()
                    .map(|number| number.to_string())
                    .or_else(|| value.as_str().map(ToOwned::to_owned))
                    .ok_or_else(|| "after must be an integer".to_string())?,
            };
            (
                "GET",
                format!(
                    "/api/v1/jobs/{}/events?after={}",
                    query_value(&string(payload, "job_id")?),
                    query_value(&after)
                ),
                None,
            )
        }
        "job.cancel" => (
            "POST",
            format!(
                "/api/v1/jobs/{}/cancel",
                query_value(&string(payload, "job_id")?)
            ),
            Some(payload.to_string()),
        ),
        "job.retry" => (
            "POST",
            format!(
                "/api/v1/jobs/{}/retry",
                query_value(&string(payload, "job_id")?)
            ),
            Some(payload.to_string()),
        ),
        _ => return Err(format!("unsupported IPC operation: {}", request.operation)),
    };
    Ok(route)
}

fn raw_request(state: &EngineState, method: &str, path: &str) -> Result<(u16, Vec<u8>), String> {
    let (token, port, _project) = token_and_endpoint(state)?;
    let address = format!("127.0.0.1:{port}");
    let mut stream = TcpStream::connect_timeout(
        &address
            .parse()
            .map_err(|error| format!("invalid engine address: {error}"))?,
        Duration::from_secs(5),
    )
    .map_err(|error| format!("engine connection failed: {error}"))?;
    stream
        .set_read_timeout(Some(Duration::from_secs(15)))
        .map_err(|error| format!("engine timeout setup failed: {error}"))?;
    stream
        .set_write_timeout(Some(Duration::from_secs(5)))
        .map_err(|error| format!("engine timeout setup failed: {error}"))?;
    let request_text = format!("{method} {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: Bearer {token}\r\nConnection: close\r\n\r\n");
    stream
        .write_all(request_text.as_bytes())
        .map_err(|error| format!("engine request failed: {error}"))?;
    stream.shutdown(Shutdown::Write).ok();
    let mut response = Vec::new();
    stream
        .read_to_end(&mut response)
        .map_err(|error| format!("engine response failed: {error}"))?;
    let separator = response
        .windows(4)
        .position(|window| window == b"\r\n\r\n")
        .ok_or_else(|| "engine response missing headers".to_string())?;
    let headers = String::from_utf8(response[..separator].to_vec())
        .map_err(|error| format!("engine response headers were not UTF-8: {error}"))?;
    let status = headers
        .lines()
        .next()
        .and_then(|line| line.split_whitespace().nth(1))
        .and_then(|value| value.parse::<u16>().ok())
        .ok_or_else(|| "engine response missing status".to_string())?;
    Ok((status, response[separator + 4..].to_vec()))
}

pub fn download_artifact(state: &EngineState, artifact_id: &str) -> Result<Vec<u8>, String> {
    let request = ProtocolRequest {
        operation: "artifact.download".into(),
        payload: json!({"artifact_id": artifact_id}),
    };
    let (method, path, _body) = route(&request)?;
    let (status, body) = raw_request(state, method, &path)?;
    if !(200..300).contains(&status) {
        let message = serde_json::from_slice::<Value>(&body)
            .ok()
            .and_then(|value| {
                value
                    .get("error")
                    .and_then(|error| error.get("message"))
                    .and_then(Value::as_str)
                    .map(ToOwned::to_owned)
            })
            .unwrap_or_else(|| "artifact download failed".to_string());
        return Err(message);
    }
    Ok(body)
}

pub fn request(state: &EngineState, protocol_request: &ProtocolRequest) -> Result<Value, String> {
    if protocol_request.operation == "workspace.state" {
        let project = request(
            state,
            &ProtocolRequest {
                operation: "project.get".into(),
                payload: json!({}),
            },
        )?;
        let chapters = request(
            state,
            &ProtocolRequest {
                operation: "chapters.list".into(),
                payload: json!({}),
            },
        )?;
        let graph = request(
            state,
            &ProtocolRequest {
                operation: "graph".into(),
                payload: json!({ "hops": 2, "limit": 200 }),
            },
        )?;
        let threads = request(
            state,
            &ProtocolRequest {
                operation: "threads.list".into(),
                payload: json!({}),
            },
        )?;
        let setup = request(
            state,
            &ProtocolRequest {
                operation: "setup.get".into(),
                payload: json!({}),
            },
        )?;
        let entities = graph.get("nodes").cloned().unwrap_or_else(|| json!([]));
        let relations = graph.get("edges").cloned().unwrap_or_else(|| json!([]));
        return Ok(json!({
            "project": project,
            "chapters": chapters.get("chapters").cloned().unwrap_or_else(|| json!([])),
            "entities": entities,
            "relations": relations,
            "threads": threads.get("threads").cloned().unwrap_or_else(|| json!([])),
            "setup": setup.get("setup").cloned().unwrap_or_else(|| json!({})),
            "demo_mode": false
        }));
    }
    let (token, port, _project) = token_and_endpoint(state)?;
    let (method, path, body) = route(protocol_request)?;
    let body = body.unwrap_or_default();
    let address = format!("127.0.0.1:{port}");
    let mut stream = TcpStream::connect_timeout(
        &address
            .parse()
            .map_err(|error| format!("invalid engine address: {error}"))?,
        Duration::from_secs(5),
    )
    .map_err(|error| format!("engine connection failed: {error}"))?;
    stream
        .set_read_timeout(Some(Duration::from_secs(15)))
        .map_err(|error| format!("engine timeout setup failed: {error}"))?;
    stream
        .set_write_timeout(Some(Duration::from_secs(5)))
        .map_err(|error| format!("engine timeout setup failed: {error}"))?;
    let request_text = if method == "GET" {
        format!("GET {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: Bearer {token}\r\nConnection: close\r\n\r\n")
    } else {
        format!("{method} {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: Bearer {token}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}", body.len())
    };
    stream
        .write_all(request_text.as_bytes())
        .map_err(|error| format!("engine request failed: {error}"))?;
    stream.shutdown(Shutdown::Write).ok();
    let mut response = Vec::new();
    stream
        .read_to_end(&mut response)
        .map_err(|error| format!("engine response failed: {error}"))?;
    let response = String::from_utf8(response)
        .map_err(|error| format!("engine response was not UTF-8: {error}"))?;
    let (headers, payload) = response
        .split_once("\r\n\r\n")
        .ok_or_else(|| "engine response missing headers".to_string())?;
    let status = headers
        .lines()
        .next()
        .and_then(|line| line.split_whitespace().nth(1))
        .and_then(|value| value.parse::<u16>().ok())
        .ok_or_else(|| "engine response missing status".to_string())?;
    let value: Value = serde_json::from_str(payload)
        .map_err(|error| format!("engine response was not JSON: {error}"))?;
    if !(200..300).contains(&status) {
        let message = value
            .get("error")
            .and_then(|error| error.get("message"))
            .and_then(Value::as_str)
            .unwrap_or("engine request failed");
        return Err(message.to_string());
    }
    Ok(value)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_known_operations_are_routable() {
        let request = ProtocolRequest {
            operation: "chapter.get".into(),
            payload: json!({"chapter_id": "ch/一"}),
        };
        let (method, path, body) = route(&request).expect("known operation");
        assert_eq!(method, "GET");
        assert_eq!(path, "/api/v1/chapters/ch%2F%E4%B8%80");
        assert!(body.is_none());

        let unknown = ProtocolRequest {
            operation: "url.proxy".into(),
            payload: json!({"url": "http://evil"}),
        };
        assert!(route(&unknown).is_err());

        let setup = ProtocolRequest {
            operation: "setup.update".into(),
            payload: json!({"status": "in_progress"}),
        };
        let (method, path, body) = route(&setup).expect("setup operation");
        assert_eq!(method, "PUT");
        assert_eq!(path, "/api/v1/setup");
        assert!(body.is_some());

        let import = ProtocolRequest {
            operation: "import.apply".into(),
            payload: json!({"import_id": "import-1", "idempotency_key": "once"}),
        };
        let (method, path, body) = route(&import).expect("import operation");
        assert_eq!(method, "POST");
        assert_eq!(path, "/api/v1/imports/import-1/apply");
        assert!(body.is_some());

        let import_get = ProtocolRequest {
            operation: "import.get".into(),
            payload: json!({"import_id": "import-1"}),
        };
        let (method, path, body) = route(&import_get).expect("import get operation");
        assert_eq!(method, "GET");
        assert_eq!(path, "/api/v1/imports/import-1");
        assert!(body.is_none());

        let entity = ProtocolRequest {
            operation: "entity.create".into(),
            payload: json!({"name": "Lin", "type": "character"}),
        };
        let (method, path, body) = route(&entity).expect("entity operation");
        assert_eq!(method, "POST");
        assert_eq!(path, "/api/v1/entities");
        assert!(body.is_some());
    }

    #[test]
    fn narrative_operations_use_fixed_project_routes() {
        let cases = [
            (
                "card_set.create",
                json!({"chapter_id": "ch-1", "expected_revision_id": "rev-1"}),
                "POST",
                "/api/v1/card-sets",
            ),
            (
                "card_set.get",
                json!({"card_set_id": "card-set-1"}),
                "GET",
                "/api/v1/card-sets/card-set-1",
            ),
            (
                "narrative.session.create",
                json!({"chapter_id": "ch-1", "card_set_id": "card-set-1"}),
                "POST",
                "/api/v1/narrative/sessions",
            ),
            (
                "narrative.session.get",
                json!({"generation_id": "generation-1"}),
                "GET",
                "/api/v1/narrative/sessions/generation-1",
            ),
            (
                "narrative.directions.generate",
                json!({"generation_id": "generation-1", "option_count": 3}),
                "POST",
                "/api/v1/narrative/sessions/generation-1/directions",
            ),
            (
                "narrative.direction.decide",
                json!({"generation_id": "generation-1", "selected_ids": ["direction-1"]}),
                "POST",
                "/api/v1/narrative/sessions/generation-1/decision",
            ),
            (
                "narrative.outline.generate",
                json!({"generation_id": "generation-1", "decision_id": "decision-1"}),
                "POST",
                "/api/v1/narrative/sessions/generation-1/outline",
            ),
            (
                "narrative.draft.generate",
                json!({"generation_id": "generation-1", "draft_run_id": "draft-1"}),
                "POST",
                "/api/v1/narrative/sessions/generation-1/draft",
            ),
            (
                "narrative.audit.generate",
                json!({"generation_id": "generation-1", "draft_run_id": "draft-1"}),
                "POST",
                "/api/v1/narrative/sessions/generation-1/audit",
            ),
            (
                "narrative.draft.apply",
                json!({"draft_run_id": "draft-1", "expected_revision_id": "rev-1"}),
                "POST",
                "/api/v1/narrative/drafts/draft-1/apply",
            ),
        ];

        for (operation, payload, expected_method, expected_path) in cases {
            let request = ProtocolRequest {
                operation: operation.into(),
                payload,
            };
            let (method, path, _) =
                route(&request).expect("narrative operation should be routable");
            assert_eq!(method, expected_method, "{operation}");
            assert_eq!(path, expected_path, "{operation}");
        }

        let events = ProtocolRequest {
            operation: "job.events".into(),
            payload: json!({"job_id": "job-1", "after": 7}),
        };
        let (method, path, body) = route(&events).expect("job events operation");
        assert_eq!(method, "GET");
        assert_eq!(path, "/api/v1/jobs/job-1/events?after=7");
        assert!(body.is_none());
    }

    #[test]
    fn rag_and_job_operations_keep_the_typed_local_routes() {
        let cases = [
            (
                "rag.settings.reranker.test",
                json!({"reranker_model": "bge-reranker-v2"}),
                "POST",
                "/api/v1/settings/rag/reranker/test",
            ),
            (
                "rag.index.rebuild",
                json!({"idempotency_key": "rag-1"}),
                "POST",
                "/api/v1/rag/index/rebuild",
            ),
            (
                "job.get",
                json!({"job_id": "job-1"}),
                "GET",
                "/api/v1/jobs/job-1",
            ),
            (
                "job.cancel",
                json!({"job_id": "job-1"}),
                "POST",
                "/api/v1/jobs/job-1/cancel",
            ),
            (
                "job.retry",
                json!({"job_id": "job-1", "idempotency_key": "retry-1"}),
                "POST",
                "/api/v1/jobs/job-1/retry",
            ),
        ];
        for (operation, payload, expected_method, expected_path) in cases {
            let request = ProtocolRequest {
                operation: operation.into(),
                payload,
            };
            let (method, path, _) = route(&request).expect("RAG/job operation should be routable");
            assert_eq!(method, expected_method, "{operation}");
            assert_eq!(path, expected_path, "{operation}");
        }
    }

    #[test]
    fn artifact_download_uses_the_authenticated_content_route() {
        let request = ProtocolRequest {
            operation: "artifact.download".into(),
            payload: json!({"artifact_id": "artifact-1"}),
        };
        let (method, path, body) = route(&request).expect("artifact download operation");
        assert_eq!(method, "GET");
        assert_eq!(path, "/api/v1/artifacts/artifact-1");
        assert!(body.is_none());
    }
}
