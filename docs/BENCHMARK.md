# Local recall benchmark

On 26 December 2026, the hybrid engine placed the labelled passage in its first five results on all eight development queries at each tested size. Keyword search alone succeeded on two. The small, synthetic dataset helped tune the ranker. These results do not estimate recall on independent personal notes.

| Short notes | Keyword build | Vector build | Database | Peak process RAM | Keyword median / p95 | Hybrid median / p95 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 0.04 s | 0.64 s | 1.9 MiB | 107 MiB | 0.60 / 1.45 ms | 2.40 / 5.05 ms |
| 10,000 | 0.29 s | 0.80 s | 18.7 MiB | 107 MiB | 2.55 / 7.96 ms | 16.35 / 29.41 ms |
| 200,000 | 5.40 s | 18.10 s | 377.7 MiB | 107 MiB | 32.65 / 99.28 ms | 324.70 / 370.84 ms |

The harness builds a temporary SQLite catalogue from generated records. Each query has one labelled answer among repetitive distractors. For example, “returning home and personal growth” must find a passage about learning Sesotho and the kid who came back. Competing notes mention home improvements. The benchmark runs eight queries three times per mode, giving 24 latency samples. Top-five accuracy uses the first round. Reported RAM is the cumulative process peak working set and excludes the OS file cache. The first vector build pays for model load.

The timings cover passage ingestion and retrieval. They exclude Markdown traversal, the initial model download, MCP transport and conversational inference. Longer notes generate more passages. The current exact vector scan scales with passage count. Repeat the test with representative long documents and fresh, independently labelled queries before choosing a different index.

## Reproduce from the checkout

```powershell
.venv\Scripts\python.exe -m pip install -e ".[semantic,test]"
.venv\Scripts\python.exe -m brain.retrieval
.venv\Scripts\python.exe -m scripts.benchmark
.venv\Scripts\python.exe -m pytest -q tests/test_retrieval.py
```

The explicit setup command downloads the pinned tokenizer and weights into the ignored `data/embeddings/` directory and verifies their SHA-256 digests. Set `AI_TEACHER_EMBEDDINGS_PATH` to change this directory. Search runs offline. Setting `AI_TEACHER_EMBEDDINGS=off` forces keyword and link retrieval. The benchmark overrides this switch within its own process for the comparison.

## Runtime

- Windows 11 build 26300, Ryzen 7 9700X, 32 GB RAM. Radeon RX 9070 XT driver 32.0.32015.7029. Retrieval ran on CPU with no GPU allocations.
- Python 3.12.16, SQLite 3.55.0, sqlite-vec 0.1.9, NumPy 2.5.5, tokenizers 0.23.3, safetensors 0.8.0.
- `minishlab/potion-base-8M` revision `bf8b056651a2c21b8d2565580b8569da283cab23`. Static token vectors, mean pooling, unit normalisation, 256 dimensions in float32. Passage input is up to 300 title characters plus 900 body characters. Queries use up to 2,000 characters.
- Only changed passages enter the embedding queue. Interactive recall processes up to 512 pending vectors at once and flags incomplete coverage. An explicit reindex drains the queue. An incompatible model revision invalidates all vectors. Retrieval tests exercise edits, reordering, deletion, disabled and missing embeddings, and incremental index availability.
