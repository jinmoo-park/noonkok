import { NextRequest, NextResponse } from 'next/server';

export const maxDuration = 300;

export async function POST(request: NextRequest) {
  try {
    const formData = await request.formData();
    
    // FastAPI runs on internal port, Next.js proxies to it
    // Use environment variable if set, otherwise default to 8081
    // In Cloud Run, both services run in the same container, so localhost works
    const fastApiPort = process.env.FASTAPI_PORT || '8081';
    const backendUrl = `http://localhost:${fastApiPort}/analyze`;
    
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
    console.error('API route error:', error);
    return NextResponse.json(
      { error: error instanceof Error ? error.message : 'Unknown error' },
      { status: 500 }
    );
  }
}
