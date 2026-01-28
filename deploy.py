#!/usr/bin/env python3
"""
Cloud Run 배포 자동화 스크립트
Jinja2 템플릿을 사용하여 cloudbuild.yaml을 생성하고 Cloud Build를 실행합니다.
"""
import os
import sys
import subprocess
from jinja2 import Template
from pathlib import Path


def load_config():
    """환경 변수 또는 설정 파일에서 배포 설정을 로드합니다."""
    config = {
        'PROJECT_ID': os.environ.get('PROJECT_ID', 'jinmoo-1d59a'),
        'SERVICE_NAME': os.environ.get('SERVICE_NAME', 'jinmoo'),
        'REGION': os.environ.get('REGION', 'asia-northeast3'),
        'GEMINI_API_KEY': os.environ.get('GEMINI_API_KEY', ''),
        'MEMORY': os.environ.get('MEMORY', '4Gi'),
        'TIMEOUT': os.environ.get('TIMEOUT', '600'),
        'COMMIT_SHA': os.environ.get('COMMIT_SHA', 'latest'),
    }
    
    # GEMINI_API_KEY가 없으면 에러
    if not config['GEMINI_API_KEY']:
        print("❌ 오류: GEMINI_API_KEY 환경 변수가 설정되지 않았습니다.")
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
    
    cmd = [
        'gcloud', 'builds', 'submit',
        '--config', 'cloudbuild.yaml',
        '--project', config['PROJECT_ID']
    ]
    
    print(f"실행 명령: {' '.join(cmd)}")
    
    try:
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
