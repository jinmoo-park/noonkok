import { NextRequest, NextResponse } from 'next/server';

export const maxDuration = 300;

export async function POST(request: NextRequest) {
  // FastAPI runs on internal port, Next.js proxies to it
  // Use environment variable if set, otherwise default to 8080
  // In Cloud Run, both services run in the same container, so localhost works
  // 로컬 개발: 백엔드는 8080, 배포 환경: start.sh에서 설정한 포트 사용
  const fastApiPort = process.env.FASTAPI_PORT || '8080';
  const backendUrl = `http://localhost:${fastApiPort}/analyze`;
  
  try {
    const formData = await request.formData();
    
    console.log(`[API Route] 프록시 요청: ${backendUrl}`);
    
    const response = await fetch(backendUrl, {
      method: 'POST',
      body: formData,
    });

    if (!response.ok) {
      const errorText = await response.text();
      return NextResponse.json(
        { error: errorText },
        { status: response.status }
      );
    }

    const data = await response.json();
    return NextResponse.json(data);
    
  } catch (error) {
    console.error('[API Route] 오류 발생:', error);
    const errorMessage = error instanceof Error ? error.message : 'Unknown error';
    console.error('[API Route] 오류 상세:', errorMessage);
    // 백엔드 연결 실패 시 더 자세한 메시지
    if (errorMessage.includes('fetch failed') || errorMessage.includes('ECONNREFUSED')) {
      return NextResponse.json(
        { error: `백엔드 서버에 연결할 수 없습니다. 포트 ${fastApiPort}에서 실행 중인지 확인하세요.` },
        { status: 503 }
      );
    }
    return NextResponse.json(
      { error: errorMessage },
      { status: 500 }
    );
  }
}
