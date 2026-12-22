# DocAI: version-aware document Q&A platform

Read PROJECT.md before writing any code. It is the spec.

## Owner
Anish, CS undergraduate. This goes on his resume, so he must be able to explain every part.

## Stack
- Backend: Python 3.12, FastAPI, SQLAlchemy, Alembic, Pydantic
- Data: PostgreSQL with pgvector and full-text search
- AI: LangGraph, sentence-transformers, AWS Bedrock for generation
- Ingestion: pypdf, Tesseract OCR
- Frontend: React (Vite), Tailwind CSS. Custom theme, no default blues.
- Tests: pytest. Deploy: Docker Compose on one AWS EC2 instance, S3 for files.

## How to work
- Follow the build order. Run each step, then report what works in 2-3 lines.
- Explain each key design choice simply so I can defend it.
- Do what the spec says; list other ideas at the end.
- Test what you changed, once; full suite at the end. Test tenant isolation thoroughly.
- Finish a feature properly or cut it. Nothing half done.

## Honesty
- Report only metrics the eval actually produced.
- Say in the README what is unfinished or simplified.

## AWS and secrets
- No secrets in the repo. Use an IAM role on EC2, `.env` locally, commit `.env.example`.
- Ask before creating, changing or deleting any AWS resource, and say what it costs.
- Set up a budget alert first. Write teardown steps in the README.

## AWS Free Tier
- The owner is on the free tier. Before creating anything, confirm the plan type, remaining
  credits and expiry date in the Billing console.
- Build and test everything locally first. Deploy last.
- One EC2 instance, m7i-flex.large (8 GB) if the account lists it as eligible. Stop it when
  not in use.
- No RDS, NAT gateway, load balancer or OpenSearch. Postgres runs in Docker on the instance.
- Generation: a low-cost Amazon Nova model on Bedrock. Embeddings and reranking run locally
  with small models. Keep a config switch for a local or mock LLM during development.
