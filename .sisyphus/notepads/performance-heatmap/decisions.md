# Architectural Decisions

## [2026-01-28] Retry Logic Strategy
- **Decision**: Restore original retry settings (max_retries=3, backoff: delay * (2 ** attempt) * 2.5)
- **Rationale**: Current settings (max_retries=5, backoff: 5 * (2 ** attempt)) cause 155s max wait vs 48s original
- **Alternative Rejected**: Adding timeout (user explicitly requested "logical solution" over timeout)

## [2026-01-28] Heatmap Color Choice
- **Decision**: Blue single-tone (RGB: 0, 50, 170)
- **Rationale**: Black overlay not visible, red already used for drop-off risk
- **Alpha Strategy**: High attention = transparent, low attention = opaque blue
