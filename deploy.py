#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Cloud Run 배포 자동화 스크립트
Jinja2 템플릿을 사용하여 cloudbuild.yaml을 생성하고 Cloud Build를 실행합니다.
"""
import os
import sys
import json
import subprocess
from jinja2 import Template
from pathlib import Path

# Windows 콘솔 인코딩 설정
if sys.platform == 'win32':
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')


def load_env_file(env_path):
    """.env 파일에서 환경 변수를 로드합니다."""
    env_vars = {}
    if os.path.exists(env_path):
        with open(env_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, value = line.split('=', 1)
                    env_vars[key.strip()] = value.strip().strip('"').strip("'")
    return env_vars


def load_config():
    """설정 파일 또는 환경 변수에서 배포 설정을 로드합니다."""
    # 먼저 deploy.config.json 파일을 읽습니다
    config_file = Path('deploy.config.json')
    config = {}
    
    if config_file.exists():
        with open(config_file, 'r', encoding='utf-8') as f:
            config = json.load(f)
        print(f"✅ 설정 파일 로드: {config_file}")
    else:
        print(f"⚠️  설정 파일을 찾을 수 없습니다: {config_file}")
        print("   기본값을 사용합니다.")
        config = {
            'PROJECT_ID': 'order-scraping-479501',
            'SERVICE_NAME': 'noonkok',
            'REGION': 'asia-northeast3',
            'MEMORY': '4Gi',
            'TIMEOUT': '600',
            'COMMIT_SHA': 'latest',
        }
    
    # 환경 변수로 오버라이드 가능
    config['PROJECT_ID'] = os.environ.get('PROJECT_ID', config.get('PROJECT_ID', 'order-scraping-479501'))
    config['SERVICE_NAME'] = os.environ.get('SERVICE_NAME', config.get('SERVICE_NAME', 'noonkok'))
    config['REGION'] = os.environ.get('REGION', config.get('REGION', 'asia-northeast3'))
    config['MEMORY'] = os.environ.get('MEMORY', config.get('MEMORY', '4Gi'))
    config['TIMEOUT'] = os.environ.get('TIMEOUT', config.get('TIMEOUT', '600'))
    config['COMMIT_SHA'] = os.environ.get('COMMIT_SHA', config.get('COMMIT_SHA', 'latest'))
    
    # GEMINI_API_KEY는 .env 파일에서 읽거나 환경 변수에서 가져옵니다
    gemini_api_key = os.environ.get('GEMINI_API_KEY', '')
    
    if not gemini_api_key:
        # backend/.env 파일에서 읽기 시도
        backend_env = Path('backend/.env')
        if backend_env.exists():
            env_vars = load_env_file(backend_env)
            gemini_api_key = env_vars.get('GEMINI_API_KEY', '')
        
        # 루트 .env 파일도 확인
        if not gemini_api_key:
            root_env = Path('.env')
            if root_env.exists():
                env_vars = load_env_file(root_env)
                gemini_api_key = env_vars.get('GEMINI_API_KEY', '')
    
    config['GEMINI_API_KEY'] = gemini_api_key
    
    # GEMINI_API_KEY가 없으면 에러
    if not config['GEMINI_API_KEY']:
        print("❌ 오류: GEMINI_API_KEY를 찾을 수 없습니다.")
        print("   backend/.env 또는 .env 파일에 GEMINI_API_KEY를 설정하거나,")
        print("   환경 변수로 GEMINI_API_KEY를 설정해주세요.")
        sys.exit(1)
    
    return config


def render_template(config):
    """Jinja2 템플릿을 렌더링하여 cloudbuild.yaml을 생성합니다."""
    template_path = Path('cloudbuild.yaml.jinja2')
    
    if not template_path.exists():
        print(f"❌ 오류: {template_path} 파일을 찾을 수 없습니다.")
        sys.exit(1)
    
    with open(template_path, 'r', encoding='utf-8') as f:
        template_content = f.read()
    
    template = Template(template_content)
    rendered = template.render(**config)
    
    output_path = Path('cloudbuild.yaml')
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(rendered)
    
    print(f"✅ {output_path} 생성 완료")
    return output_path


def run_cloud_build(config):
    """Cloud Build를 실행합니다."""
    print("🚀 Cloud Build 시작...")
    
    # substitutions 문자열 생성 (Cloud Build는 _로 시작하는 키만 허용)
    substitutions = [
        f"_SERVICE_NAME={config['SERVICE_NAME']}",
        f"_REGION={config['REGION']}",
        f"_MEMORY={config['MEMORY']}",
        f"_TIMEOUT={config['TIMEOUT']}",
        f"_GEMINI_API_KEY={config['GEMINI_API_KEY']}"
    ]
    substitutions_str = ','.join(substitutions)
    
    cmd = [
        'gcloud', 'builds', 'submit',
        '--config', 'cloudbuild.yaml',
        '--project', config['PROJECT_ID'],
        '--substitutions', substitutions_str
    ]
    
    print(f"실행 명령: {' '.join(cmd[:6])} --substitutions [REDACTED]")
    
    try:
        # Windows에서 PATH 문제를 해결하기 위해 shell=True 사용
        if sys.platform == 'win32':
            result = subprocess.run(' '.join(cmd), shell=True, check=True)
        else:
            result = subprocess.run(cmd, check=True)
        print("✅ 배포 완료!")
        return True
    except subprocess.CalledProcessError as e:
        print(f"❌ 배포 실패: {e}")
        return False
    except FileNotFoundError:
        print("❌ 오류: gcloud CLI가 설치되어 있지 않습니다.")
        print("   https://cloud.google.com/sdk/docs/install 에서 설치하세요.")
        return False


def main():
    """메인 함수"""
    print("=" * 60)
    print("Cloud Run 배포 자동화")
    print("=" * 60)
    
    # 설정 로드
    config = load_config()
    print(f"\n📋 배포 설정:")
    print(f"   프로젝트: {config['PROJECT_ID']}")
    print(f"   서비스: {config['SERVICE_NAME']}")
    print(f"   리전: {config['REGION']}")
    print(f"   메모리: {config['MEMORY']}")
    print(f"   타임아웃: {config['TIMEOUT']}초")
    
    # 템플릿 렌더링
    print("\n📝 cloudbuild.yaml 생성 중...")
    render_template(config)
    
    # Cloud Build 실행
    print("\n🔨 Cloud Build 실행 중...")
    success = run_cloud_build(config)
    
    if success:
        print("\n" + "=" * 60)
        print("✅ 배포가 성공적으로 완료되었습니다!")
        print("=" * 60)
        sys.exit(0)
    else:
        print("\n" + "=" * 60)
        print("❌ 배포 중 오류가 발생했습니다.")
        print("=" * 60)
        sys.exit(1)


if __name__ == '__main__':
    main()
