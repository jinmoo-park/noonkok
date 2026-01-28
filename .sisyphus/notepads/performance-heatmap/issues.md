# Known Issues & Gotchas

## [2026-01-28] Current State
- **Issue**: Parallel processing appears to hang mid-analysis
- **Root Cause**: max_retries=5 with exponential backoff = 155s max wait per tile
- **Impact**: When all tiles hit 503 simultaneously, entire batch appears frozen
- **Fix**: Restore original retry settings

## API Characteristics
- **Model**: gemini-3-flash-preview (preview = potentially unstable)
- **No Timeout**: API can wait indefinitely (user preference)
- **Rate Limiting**: 503 errors occur under load
