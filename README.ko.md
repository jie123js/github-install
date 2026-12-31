<p align="center">
  <a href="./README.md">简体中文</a> · <a href="./README.en.md">English</a> · <a href="./README.zh-TW.md">繁體中文</a> · <a href="./README.ja.md">日本語</a> · <b>한국어</b>
</p>

# GitStore · 오픈소스 원클릭 스토어

GitHub를 App Store처럼 쉽고 편리하게 사용할 수 있는 오픈소스 앱 스토어입니다. 전체 검색, 일간/주간/월간 랭킹, 다국어 자동 번역, 설치 방식 자동 분석, 독립 폴더/가상환경 원클릭 설치, 통합 앱 관리, 공유 포스터 생성 및 네이티브 데스크톱 클라이언트(Python 없이 실행되는 Windows `.exe` 패키징 지원)를 제공합니다.

## 주요 기능

### 1. 탐색, 랭킹 및 엄선 라이브러리
- **검증된 엄선 앱 68종 × 10개 카테고리**: AI/LLM(8), 생산성(8), 셀프호스팅(7), 미디어(7), 디자인(6), 개발 도구(12), 시스템(6), 네트워크(5), 브라우저 확장(4), 보안/프라이버시(5).
- **5가지 실시간 랭킹**: 공식 엄선, 오늘의 급상승, 주간 인기, 월간 트렌드, 누적 스타 순 (페이지네이션 및 Star/최근 업데이트/Fork 정렬 지원).
- **8가지 스타터 컬렉션**: 용도별 추천 묶음을 원클릭으로 북마크하거나 일괄 설치 대기열에 추가할 수 있습니다.
- **스마트 검색 및 링크 바로가기**: 자연어 의도 검색과 `https://github.com/owner/repo` URL 붙여넣기 즉시 분석을 지원합니다.

### 2. 자동 유형 감지 및 가이드형 설치
- **Release 바이너리(OS + CPU 아키텍처 엄격 필터)**: 토큰 경계 매칭으로 비호환 아키텍처를 강제 제외합니다(`AMD64`/`x86_64` PC에서 `ARM64`가 잘못 선택되는 문제 및 `PowerToysUserSetup` 내 `suse` 오탐 수정). 리소스 누락을 막기 위해 단일 `.exe`보다 완전한 `.zip` 패키지를 우선합니다.
- **다양한 설치 전략 자동 지원**:
  - 포터블 압축 파일 / 공식 설치 프로그램 / Winget
  - Python 소스 및 패키지(시스템 환경을 건드리지 않는 독립 `.venv`)
  - Node.js 앱 및 **MCP / CLI 도구**: `mcp.json` / `mcpName` / `bin` 항목을 자동 인식하고 **배포된 사전 빌드 npm 패키지를 우선 설치**(`--ignore-scripts`로 `.nvmrc` 버전 잠금 및 `prebuild-install` 멈춤 방지), 원클릭 빌드(`POST /api/installed/build`) 및 Cursor / Claude Code / Antigravity용 `mcp.json` 복사 버튼과 터미널 가이드를 제공합니다.
  - Docker / Docker Compose
  - 브라우저 확장 프로그램(`manifest.json` 자동 탐색, `--load-extension` 독립 체험 창 및 스토어 링크)
  - VS Code 확장 프로그램(`.vsix`를 `code --install-extension`으로 자동 설치)
  - Tampermonkey 유저스크립트(`.user.js`)
- **SSE 실시간 설치 터미널 및 스크립트 내보내기**: 진행률, 단계별 로그, 중간 취소를 지원하며 Windows `.bat` / macOS·Linux `.sh` 설치 스크립트를 내려받을 수 있습니다.

### 3. 보안 및 안정성
- **GitHub 공식 직결 SHA-256 검증**: 미러 다운로드 후 공식 체크섬과 대조하며 불일치 시 즉시 파일을 삭제하고 중단합니다.
- **로컬 CSRF 보호 및 토큰 자동 갱신**: 실행 시 무작위 `SESSION_TOKEN`을 페이지에 주입하고 모든 `POST` 요청에 `X-GitStore-Token` 및 동일 출처 `Origin`/`Referer` 검증, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`를 적용합니다. 서버 재시작 후 기존 탭에서 `403`이 발생하면 토큰을 자동 갱신해 한 번 재시도합니다.
- **장애 허용, 다중 버전 자동 전환 및 경로 자동 복구**:
  - 크로스 플랫폼 기본 설치 루트(`~/GitStoreApps`)와 잘못된 드라이브 경로 자동 복구;
  - 여러 경로에서 가장 높은 버전의 Node.js / `npm`을 자동 선택(이전 `nvm` 버전을 우회하고 자식 프로세스에 최신 `PATH` 주입), 재시작 없이 Windows 레지스트리 `PATH` 동기화;
  - Winget의 "이미 최신 버전" 종료 코드(`2316632107`)를 성공으로 안내;
  - 웹 앱 포트 충돌 자동 회피, 미러 전환 및 직결 폴백, GitHub REST API 제한(403) 시 Releases 웹 페이지 파싱 폴백.
- **격리 범위 명시**: 포터블 `.zip`과 Python `.venv`는 앱 전용 폴더에 격리되며, Winget 및 시스템 설치 프로그램은 OS 표준 경로에 설치된 뒤 제거 시 해당 제거기(`winget uninstall` / `docker rm -f` / `docker compose down`)를 호출합니다.

### 4. 다국어 자동 번역
- **简体中文 / 繁體中文 / English / 日本語 / 한국어** 실시간 UI 전환.
- 배치 번역(Google Translate + MyMemory 폴백, 선택적 OpenAI 호환 LLM), 영구 SQLite 캐시 및 README 원클릭 번역 지원.

### 5. 초보자 및 파워 유저 편의 기능
- **「이 PC에서 바로 설치 가능만 보기」 필터 & 환경 진단**: OS, CPU, RAM, 물리 GPU/VRAM, Chrome/Edge 및 `git` / `python` / `node` / `docker` / `winget` / `vscode` / `ffmpeg` 감지, 누락 도구는 Winget으로 원클릭 설치.
- **가로 비교, 북마크, 최근 본 항목, 스택 JSON 내보내기/가져오기 및 영구 일괄 설치 큐**.
- **통합 앱 관리**: 시작 / 중지 / 모두 중지, 재시작 후 PID 복구, 업데이트 확인, 바탕화면 바로가기, 전용 터미널, `.env` 편집기.
- **빠른 초기 로딩 및 부드러운 전환 애니메이션**: 백그라운드 환경 진단(`get_environment_fast()` + 락 중복 제거)으로 콜드 스타트를 약 12초에서 1초 미만으로 단축했으며 상단 그라데이션 진행 바, 다크/라이트 스켈레톤 카드, 페이드인 효과를 추가했습니다.
- **GBK / UTF-8 자동 디코딩 및 정밀 오류 진단**: 아키텍처 불일치, 포트 충돌, 모듈 누락, 구버전 Node, `.nvmrc` 잠금, 미빌드 소스, `package.json` 누락, Winget 최신 버전 상태 등을 정확히 진단합니다.

---

## 빠른 시작

### 방법 1: 네이티브 데스크톱 GUI (권장, 콘솔 창 없음)
```bash
pip install -r requirements-desktop.txt
python desktop.py
```
Windows에서는 `start_gui.bat`을 더블 클릭해도 됩니다.

### 방법 2: 독립 실행형 Windows `.exe` 빌드 (Python 불필요)
- `build_exe.bat`을 실행하면 `dist\GitStore\GitStore.exe`가 생성됩니다.
- 패키징 버전의 DB, 캐시, WebView 데이터는 `%LOCALAPPDATA%\GitStore`에 저장됩니다.

### 방법 3: 무의존성 브라우저 모드
- **Windows**: `start.bat` 더블 클릭 또는 `python server.py --port 8765 --open`
- **macOS / Linux**: `./start.sh` 또는 `python3 server.py --port 8765 --open`

실행 후 `http://127.0.0.1:8765`에 접속하세요.

---

## 개발 및 테스트

```bash
# 핵심 단위 테스트 실행 (16개)
python -m unittest discover -s tests -v

# 데스크톱 헤드리스 자가 점검 (GitStore.exe --smoke-test --smoke-out report.json 동일 지원)
python desktop.py --smoke-test
```

---

## 변경 로그

### 2026-12-31
- **5개 언어 README 추가**: `English` / `繁體中文` / `日本語` / `한국어` 전체 번역본과 상단 언어 전환 바 추가.
- **초기 로딩 가속 및 애니메이션**: `get_environment_fast()`로 콜드 로드를 ~12s에서 <1s로 단축하고 상단 진행 바 및 스켈레톤 카드 추가.
- **MCP / CLI 감지 및 사전 빌드 npm 우선 설치**: `--ignore-scripts`로 사전 빌드 npm 패키지를 우선 설치하고 `.nvmrc` 잠금을 자동 우회. 원클릭 빌드, `mcp.json` 복사 및 4단계 초보자 가이드 추가.
- **Node.js 다중 버전 자동 전환 및 Winget 개선**: 구버전 `nvm`을 우회해 최신 버전을 자동 선택하며 `2316632107`을 성공으로 안내.
- **안정성 및 보안 수정**: 재시작 시 CSRF 토큰 자동 갱신, 실행 작업 디렉터리 덮어쓰기·`2026` 오탐·10% 멈춤 UI·데스크톱 외부 링크 `apiPost` 오류 수정 및 테스트 16개 통과.

---

## 면책 조항

GitStore는 오픈소스 탐색 및 로컬 설치 보조 도구입니다. 모든 앱과 소스코드는 제3자 GitHub 저장소에서 제공됩니다. 체크섬이 제공되는 경우 공식 SHA-256 검증 및 로컬 CSRF 보호를 수행하지만, 설치 프로그램이나 실행 파일을 구동하기 전에 프로젝트 출처와 안전성을 직접 확인해 주세요.
