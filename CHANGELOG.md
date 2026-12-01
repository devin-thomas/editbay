# Changelog

## 1.1.0

Three skills join: `cinematic-grammar` (named shots per beat), `film-critic` (blind critic rounds capped at three by `critic_gate.py`, with `frame_metrics.py`) and `short-form-clip-pipeline` (rights and quality gates, owner approval of first posts, post health and a share-rate scoreboard, run by `clip_pipeline.py`). `video-director` routes to them. The tools have standard-library tests in `tests/`.

## 1.0.1

`render-verify` and `video-director` now carry hard bounds: a stop time, a render budget and a three-round review cap, written into `EDIT.md` before any render. Only a reproduced defect sends work back, taste notes go to `HUMAN_QUEUE.md`, and a delivered master stays frozen until every output from it is finished.

## 1.0.0

First release. The plugin, its skills and the read-only remote MCP are versioned 1.0.0.

## Public preparation

Prepared a history-free distribution boundary, a neutral showcase, explicit hosted-document publication, and a combined showcase/MCP deployment configuration.

Publication, production deployment, and host-specific media acceptance remain separate release steps. No historical production logs or personal workflow records are included here.
