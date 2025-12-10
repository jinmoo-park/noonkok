"use client";

import React, { useState, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { Upload, Eye, Zap, AlertCircle, CheckCircle, ArrowRight, Activity, BarChart3, Layers, TrendingDown } from 'lucide-react';
import { clsx, type ClassValue } from 'clsx';
import { twMerge } from 'tailwind-merge';
import imageCompression from 'browser-image-compression';
import UploadMinimal from './components/UploadMinimal';

function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

// Helper to load image and get dimensions
const loadImage = (file: File): Promise<HTMLImageElement> => {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.src = URL.createObjectURL(file);
    img.onload = () => resolve(img);
    img.onerror = reject;
  });
};

// --- Types ---
interface SaliencyPoint {
  x: number;
  y: number;
  score: number;
  label?: string;
  drop_off_risk?: 'High' | 'Medium' | 'Low';
  drop_off_reason?: string;
}

interface AnalysisResult {
  title: string;
  category: string;
  score: number;
  flow_analysis: string;
  issues: string[];
  suggestions: string[];
}

interface APIResponse {
  heatmap_image: string; // base64
  saliency_points: SaliencyPoint[];
  analysis: AnalysisResult;
  image_height?: number;
  image_width?: number;
}

// --- Components ---

const Card = ({ children, className }: { children: React.ReactNode; className?: string }) => (
  <div className={cn("bg-white rounded-2xl p-6", className)}>
    {children}
  </div>
);

const Badge = ({ children, variant = 'default' }: { children: React.ReactNode, variant?: 'default' | 'success' | 'warning' }) => {
  const colors = {
    default: "bg-blue-500/20 text-blue-300 border-blue-500/30",
    success: "bg-emerald-500/20 text-emerald-300 border-emerald-500/30",
    warning: "bg-amber-500/20 text-amber-300 border-amber-500/30",
  };
  return (
    <span className={cn("px-3 py-1 rounded-full text-xs font-medium border", colors[variant])}>
      {children}
    </span>
  );
};

export default function Home() {
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [isCompressing, setIsCompressing] = useState(false);
  const [progress, setProgress] = useState(0);
  const [result, setResult] = useState<any>(null);
  const [viewMode, setViewMode] = useState<'original' | 'heatmap'>('original');
  const [activeTab, setActiveTab] = useState<'flow' | 'issues' | 'suggestions'>('flow');

  const imageContainerRef = useRef<HTMLDivElement>(null);

  const handlePointClick = (point: SaliencyPoint) => {
    if (imageContainerRef.current) {
      const container = imageContainerRef.current;
      const imageElement = container.querySelector('img');

      if (imageElement) {
        const img = imageElement as HTMLImageElement;
        
        // Use image_height from API response if available, otherwise use naturalHeight
        const imageHeight = result?.image_height || img.naturalHeight || img.clientHeight;
        
        // Switch to heatmap mode if not already
        if (viewMode !== 'heatmap') {
          setViewMode('heatmap');
          // Wait for render then scroll
          setTimeout(() => {
            const newImageElement = container.querySelector('img');
            if (newImageElement) {
              const newImg = newImageElement as HTMLImageElement;
              // Use image_height from API response if available
              const newImageHeight = result?.image_height || newImg.naturalHeight || newImg.clientHeight;
              const scrollY = (point.y / 1000) * newImageHeight;
              const containerHeight = container.clientHeight;
              container.scrollTo({ top: scrollY - (containerHeight / 2), behavior: 'smooth' });
            }
          }, 100);
          return;
        }

        // Calculate scroll position based on relative Y coordinate
        const scrollY = (point.y / 1000) * imageHeight;

        // Center the point in the viewport
        const containerHeight = container.clientHeight;
        const targetScroll = scrollY - (containerHeight / 2);

        container.scrollTo({
          top: targetScroll,
          behavior: 'smooth'
        });
      }
    }
  };

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files[0]) {
      const selectedFile = e.target.files[0];

      // Reset states
      setResult(null);
      setProgress(0);

      // Check if file is image
      if (!selectedFile.type.startsWith('image/')) {
        alert('이미지 파일만 업로드 가능합니다.');
        return;
      }

      try {
        setIsCompressing(true);

        // 1. Get original dimensions
        const img = await loadImage(selectedFile);
        const { width, height } = img;
        const aspectRatio = width / height;

        // 2. Determine optimal settings based on aspect ratio
        let maxWidthOrHeight = 2500; // Default for normal images

        // If it's a long detail page (Height > Width * 2)
        if (height > width * 2) {
          // We want to keep the width at least 1600px (if original is larger)
          // or keep original width if it's smaller than 1600px.
          const targetWidth = Math.min(width, 1600);

          // Calculate the corresponding height for this target width
          // targetHeight = targetWidth * (height / width)
          const targetHeight = targetWidth / aspectRatio;

          // browser-image-compression uses maxWidthOrHeight for the LONGEST side.
          // So we set it to the calculated target height.
          maxWidthOrHeight = targetHeight;

          console.log(`Long image detected. Original: ${width}x${height}. Target: ${targetWidth}x${targetHeight.toFixed(0)}`);
        } else {
          // Normal image: limit max dimension to 2500px
          maxWidthOrHeight = 2500;
        }

        // Compression options
        const options = {
          maxSizeMB: 9,
          maxWidthOrHeight: maxWidthOrHeight,
          useWebWorker: true,
          fileType: 'image/jpeg',
          initialQuality: 0.85 // Start with good quality, reduce if needed
        };

        const compressedFile = await imageCompression(selectedFile, options);

        console.log(`Compression: ${selectedFile.size / 1024 / 1024}MB -> ${compressedFile.size / 1024 / 1024}MB`);

        // Create a new File object with the original name (optional but good for UX)
        const finalFile = new File([compressedFile], selectedFile.name, {
          type: compressedFile.type,
          lastModified: Date.now(),
        });

        setFile(finalFile);
        setPreview(URL.createObjectURL(finalFile));

      } catch (error) {
        console.error('Image compression failed:', error);
        // Fallback to original file if compression fails, but warn if too big
        if (selectedFile.size > 10 * 1024 * 1024) {
          alert('이미지 압축에 실패했습니다. 10MB 이하의 이미지를 사용해주세요.');
          setFile(null);
          setPreview(null);
        } else {
          setFile(selectedFile);
          setPreview(URL.createObjectURL(selectedFile));
        }
      } finally {
        setIsCompressing(false);
      }
    }
  };

  const handleAnalyze = async () => {
    if (!file) return;

    setIsAnalyzing(true);
    setProgress(0);

    const formData = new FormData();
    formData.append("file", file);

    try {
      // API URL: use /api proxy in development, or NEXT_PUBLIC_API_URL in production
      const apiUrl = process.env.NEXT_PUBLIC_API_URL || "/api";
      console.log("API URL:", apiUrl);
      console.log("Sending request to:", `${apiUrl}/analyze`);
      
      const response = await fetch(`${apiUrl}/analyze`, {
        method: "POST",
        body: formData,
      });

      console.log("Response status:", response.status, response.statusText);
      
      if (!response.ok) {
        const errorText = await response.text();
        console.error("API Error:", errorText);
        throw new Error(`Analysis failed: ${response.status} ${response.statusText}\n${errorText}`);
      }

      // SSE 스트림 읽기
      const reader = response.body?.getReader();
      const decoder = new TextDecoder();

      if (!reader) throw new Error("No response body");

      let buffer = '';
      let resultData = null;
      let progressInterval: NodeJS.Timeout | null = null;
      let currentProgress = 0;
      let pendingSteps: Array<{step: string, maxProgress: number}> = [];
      let isAnimating = false;

      const startProgressAnimation = async (start: number, end: number) => {
        return new Promise<void>((resolve) => {
          // 이전 인터벌 클리어
          if (progressInterval) {
            clearInterval(progressInterval);
          }
          
          currentProgress = start;
          setProgress(start);
          isAnimating = true;

          // 1%씩 증가하는 인터벌 설정 (1500ms마다)
          progressInterval = setInterval(() => {
            if (currentProgress < end) {
              currentProgress += 1;
              setProgress(currentProgress);
            } else {
              if (progressInterval) {
                clearInterval(progressInterval);
                progressInterval = null;
              }
              isAnimating = false;
              resolve();
            }
          }, 1500);
        });
      };

      const processNextStep = async () => {
        if (pendingSteps.length > 0 && !isAnimating) {
          const nextStep = pendingSteps.shift();
          if (nextStep) {
            await startProgressAnimation(currentProgress, nextStep.maxProgress);
            // 다음 단계 처리
            processNextStep();
          }
        }
      };

      // 타임아웃 설정 (10분)
      const timeout = setTimeout(() => {
        reader.cancel();
        throw new Error("요청 시간이 초과되었습니다. 이미지가 너무 크거나 서버 처리에 시간이 오래 걸리고 있습니다.");
      }, 600000); // 10분
      
      try {
        let chunkCount = 0;
        while (true) {
          const { done, value } = await reader.read();
          chunkCount++;
          console.log(`Chunk ${chunkCount} read, done: ${done}, value length: ${value ? value.length : 0}`);
          
          if (done) {
            console.log("Stream ended. Total chunks:", chunkCount);
            console.log("Remaining buffer:", buffer.substring(0, 200));
            
            // 스트림이 끝났을 때 남은 버퍼 처리
            if (buffer.trim()) {
              console.log("Processing remaining buffer after stream end...");
              const lines = buffer.split('\n');
              for (const line of lines) {
                if (line.trim() && line.startsWith('data: ')) {
                  try {
                    const data = JSON.parse(line.slice(6));
                    
                    // 에러 처리
                    if (data.error) {
                      console.error("Backend error:", data.error);
                      throw new Error(`백엔드 오류: ${data.error}`);
                    }
                    
                    if (data.step && data.progress !== undefined) {
                      const step = data.step;
                      console.log(`Progress update (final): ${step} (${data.progress}%)`);
                      
                      // 구간별 최대값 설정
                      let maxProgress = 5;
                      if (step === '모델 로딩 중') {
                        maxProgress = 5;
                      } else if (step === '이미지 분할 처리 중') {
                        maxProgress = 50;
                      } else if (step === '이미지 요소 인식 중') {
                        maxProgress = 85;
                      } else if (step === 'AI 시선 분석 중') {
                        maxProgress = 95;
                      } else if (step === '결과 리포트 생성 중' || step === '완료') {
                        maxProgress = 100;
                      }
                      
                      // 대기열에 추가
                      pendingSteps.push({ step, maxProgress });
                      // 다음 단계 처리 시작
                      processNextStep();
                    }
                    
                    if (data.result) {
                      console.log("✅ Result received in final buffer! Keys:", Object.keys(data.result));
                      console.log("Result preview:", {
                        hasHeatmap: !!data.result.heatmap_image,
                        pointsCount: data.result.saliency_points?.length || 0,
                        hasAnalysis: !!data.result.analysis
                      });
                      // 인터벌 클리어
                      if (progressInterval) {
                        clearInterval(progressInterval);
                        progressInterval = null;
                      }
                      // 마지막으로 100%까지 애니메이션
                      if (currentProgress < 100) {
                        await startProgressAnimation(currentProgress, 100);
                      } else {
                        setProgress(100);
                      }
                      resultData = data.result;
                    }
                  } catch (e) {
                    console.error('Failed to parse SSE data in final buffer:', e, 'Line:', line);
                  }
                }
              }
            }
            
            break;
          }

          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split('\n');
          buffer = lines.pop() || '';

          console.log(`Received ${lines.length} lines, buffer length: ${buffer.length}`);
          
          for (const line of lines) {
            // 모든 라인 로깅 (빈 라인 제외)
            if (line.trim()) {
              console.log("Raw line:", line.substring(0, 100)); // 처음 100자만
            }
            
            if (line.startsWith('data: ')) {
              try {
                const data = JSON.parse(line.slice(6));
                
                // 에러 처리
                if (data.error) {
                  console.error("Backend error:", data.error);
                  throw new Error(`백엔드 오류: ${data.error}`);
                }
                
                if (data.step && data.progress !== undefined) {
                  const step = data.step;
                  console.log(`Progress update: ${step} (${data.progress}%)`);
                  
                  // 구간별 최대값 설정
                  let maxProgress = 5;
                  if (step === '모델 로딩 중') {
                    maxProgress = 5;
                  } else if (step === '이미지 분할 처리 중') {
                    maxProgress = 50;
                  } else if (step === '이미지 요소 인식 중') {
                    maxProgress = 85;
                  } else if (step === 'AI 시선 분석 중') {
                    maxProgress = 95;
                  } else if (step === '결과 리포트 생성 중' || step === '완료') {
                    maxProgress = 100;
                  }
                  
                  // 대기열에 추가
                  pendingSteps.push({ step, maxProgress });
                  // 다음 단계 처리 시작
                  processNextStep();
                }
                
                if (data.result) {
                  console.log("✅ Result received! Keys:", Object.keys(data.result));
                  console.log("Result preview:", {
                    hasHeatmap: !!data.result.heatmap_image,
                    pointsCount: data.result.saliency_points?.length || 0,
                    hasAnalysis: !!data.result.analysis
                  });
                  // 인터벌 클리어
                  if (progressInterval) {
                    clearInterval(progressInterval);
                    progressInterval = null;
                  }
                  // 마지막으로 100%까지 애니메이션
                  if (currentProgress < 100) {
                    await startProgressAnimation(currentProgress, 100);
                  } else {
                    setProgress(100);
                  }
                  resultData = data.result;
                } else {
                  // result가 없어도 데이터는 받았음을 로깅
                  console.log("Data received but no result field:", Object.keys(data));
                }
              } catch (e) {
                console.error('Failed to parse SSE data:', e, 'Line:', line);
              }
            }
          }
        }
      } finally {
        clearTimeout(timeout);
      }

      // 인터벌 클리어
      if (progressInterval) {
        clearInterval(progressInterval);
      }

      // 최종 결과 처리
      if (resultData) {
        setResult(resultData);
        setViewMode('heatmap');
        setIsAnalyzing(false);
      } else {
        throw new Error("결과를 받지 못했습니다. 스트림이 중간에 끊겼을 수 있습니다. 백엔드 로그를 확인해주세요.");
      }

    } catch (error) {
      console.error("Full error:", error);
      const errorMessage = error instanceof Error ? error.message : String(error);
      console.error("Error message:", errorMessage);
      alert(`Error analyzing image: ${errorMessage}`);
      setIsAnalyzing(false);
    }
  };

  return (
    <main className="min-h-screen bg-white text-slate-900 font-sans selection:bg-indigo-100 flex flex-col">
      {/* Header - Minimal */}
      <header className="w-full border-b border-slate-100 bg-white">
        <div className="max-w-6xl mx-auto px-8 h-20 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-indigo-500 to-purple-600 flex items-center justify-center">
              <Eye className="w-5 h-5 text-white" />
            </div>
            <span className="text-xl font-semibold text-slate-900 tracking-tight">
              눈콕
            </span>
          </div>
          <nav className="flex items-center">
            {!result && (
              <button 
                onClick={() => window.location.reload()} 
                className="text-sm text-slate-500 hover:text-indigo-600 transition-colors font-medium"
              >
                새로 시작
              </button>
            )}
          </nav>
        </div>
      </header>

      {/* Main Content - Minimal */}
      <div className="flex-1 flex flex-col">
        <AnimatePresence mode="wait">
          {!result ? (
            <motion.div
              key="upload"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -10 }}
              transition={{ duration: 0.4, ease: "easeOut" }}
              className="flex-1 flex flex-col items-center justify-start px-6 pt-8 pb-10"
            >
              <div className="w-full max-w-2xl mx-auto space-y-6">
                {/* Title Section - Minimal */}
                <div className="space-y-5 text-center">
                  <motion.div
                    initial={{ opacity: 0, y: 10 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ delay: 0.1 }}
                    className="space-y-2"
                  >
                    <h1 className="text-4xl md:text-5xl font-semibold text-slate-900 leading-tight tracking-tighter">
                      고객의 시선을
                    </h1>
                    <h1 className="text-4xl md:text-5xl font-bold leading-tight tracking-tighter">
                      <span className="bg-gradient-to-r from-indigo-600 via-purple-600 to-pink-500 bg-clip-text text-transparent">
                        데이터로 확인하세요
                      </span>
                    </h1>
                  </motion.div>
                  <motion.p
                    initial={{ opacity: 0, y: 10 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ delay: 0.2 }}
                    className="text-base text-slate-400 font-normal max-w-lg mx-auto leading-relaxed tracking-tight"
                  >
                    AI가 상세페이지 이미지를 분석하여<br />
                    어떤 부분에서 고객이 이탈할 확률이 높은지 알려드립니다
                  </motion.p>
                </div>

                {/* Upload Component - Minimal */}
                <motion.div
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: 0.3 }}
                >
                  <UploadMinimal
                    file={file}
                    preview={preview}
                    isCompressing={isCompressing}
                    isAnalyzing={isAnalyzing}
                    progress={progress}
                    onFileChange={handleFileChange}
                    onAnalyze={handleAnalyze}
                    onReset={() => { setFile(null); setPreview(null); }}
                  />
                </motion.div>
              </div>
            </motion.div>
          ) : (
            <motion.div
              key="dashboard"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              className="flex-1 flex gap-6 overflow-hidden min-h-0 relative px-6"
            >
              {/* Left Sidebar: Navigation - Floating/Sticky */}
              <div className="w-64 hidden lg:flex flex-col gap-2 bg-white rounded-2xl p-4 border border-slate-200 shadow-sm h-fit sticky top-6 shrink-0 self-start">
                <div className="p-4 mb-2">
                  <h2 className="font-bold text-slate-900 text-lg">분석 리포트</h2>
                  <p className="text-xs text-slate-500">AI Eye-Tracking Analysis</p>
                </div>

                <button
                  onClick={() => setActiveTab('flow')}
                  className={cn(
                    "flex items-center gap-3 px-4 py-3 rounded-xl font-bold text-sm transition-colors text-left",
                    activeTab === 'flow' ? "bg-indigo-50 text-indigo-700" : "text-slate-600 hover:bg-slate-50"
                  )}
                >
                  <Activity className="w-4 h-4" />
                  시선 흐름 & 이탈률
                </button>
                <button
                  onClick={() => setActiveTab('issues')}
                  className={cn(
                    "flex items-center gap-3 px-4 py-3 rounded-xl font-bold text-sm transition-colors text-left",
                    activeTab === 'issues' ? "bg-red-50 text-red-700" : "text-slate-600 hover:bg-slate-50"
                  )}
                >
                  <AlertCircle className="w-4 h-4" />
                  발견된 문제점
                </button>
                <button
                  onClick={() => setActiveTab('suggestions')}
                  className={cn(
                    "flex items-center gap-3 px-4 py-3 rounded-xl font-bold text-sm transition-colors text-left",
                    activeTab === 'suggestions' ? "bg-emerald-50 text-emerald-700" : "text-slate-600 hover:bg-slate-50"
                  )}
                >
                  <CheckCircle className="w-4 h-4" />
                  개선 제안 (AI)
                </button>

                <div className="mt-auto p-4 bg-slate-50 rounded-xl border border-slate-100">
                  <h4 className="font-bold text-slate-800 text-sm mb-2">📖 도움말</h4>
                  <div className="text-xs text-slate-500 leading-relaxed space-y-1">
                    <p><span className="font-bold text-slate-700">히트맵</span>: 밝은 영역일수록 시선 집중도가 높습니다.</p>
                    <p><span className="text-red-500 font-bold">●</span> 이탈 위험 높음 &nbsp;
                      <span className="text-yellow-500 font-bold">●</span> 주의 필요 &nbsp;
                      <span className="text-green-500 font-bold">●</span> 안전</p>
                  </div>
                </div>
              </div>

              {/* Center: Image Viewer */}
              <div className="flex-1 bg-slate-100 rounded-2xl border border-slate-200 shadow-inner flex flex-col relative overflow-hidden min-h-0 h-[calc(100vh-8rem)]">
                {/* Toolbar */}
                <div className="absolute top-4 left-1/2 -translate-x-1/2 bg-white/90 backdrop-blur-md border border-slate-200 rounded-full p-1 flex gap-1 shadow-lg z-20">
                  <button
                    onClick={() => setViewMode('original')}
                    className={cn(
                      "px-4 py-2 rounded-full text-sm font-bold transition-all",
                      viewMode === 'original' ? "bg-slate-900 text-white shadow-md" : "text-slate-500 hover:text-slate-900"
                    )}
                  >
                    원본
                  </button>
                  <button
                    onClick={() => setViewMode('heatmap')}
                    className={cn(
                      "px-4 py-2 rounded-full text-sm font-bold transition-all",
                      viewMode === 'heatmap' ? "bg-indigo-600 text-white shadow-md" : "text-slate-500 hover:text-indigo-600"
                    )}
                  >
                    AI 히트맵
                  </button>
                </div>

                {/* Floating Legend (Bottom Center) */}
                <div className="absolute bottom-6 left-1/2 -translate-x-1/2 z-30 bg-white/95 backdrop-blur-md px-8 py-3 rounded-full border border-slate-200 shadow-xl flex items-center gap-4 whitespace-nowrap">
                  <span className="text-xs text-slate-500 font-medium">이탈 위험</span>
                  <div className="flex items-center gap-1.5">
                    <div className="w-3 h-3 rounded-full bg-red-500 shadow-sm"></div>
                    <span className="text-xs text-slate-600 font-bold">높음</span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <div className="w-3 h-3 rounded-full bg-yellow-400 shadow-sm"></div>
                    <span className="text-xs text-slate-600 font-medium">중간</span>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <div className="w-3 h-3 rounded-full bg-green-500 shadow-sm"></div>
                    <span className="text-xs text-slate-600 font-medium">낮음</span>
                  </div>
                  <div className="w-px h-4 bg-slate-200"></div>
                  <div className="flex items-center gap-1.5">
                    <div className="w-4 h-3 bg-gradient-to-r from-gray-400 to-white rounded shadow-sm"></div>
                    <span className="text-xs text-slate-600">집중 영역</span>
                  </div>
                </div>

                {/* Image Area - FIX: absolute inset-0 대신 flex-1 w-full h-full 사용 */}
                <div
                  ref={imageContainerRef}
                  className="flex-1 w-full h-full overflow-y-auto overflow-x-auto bg-slate-50/50 scrollbar-hide"
                >
                  <div className="relative shadow-2xl rounded-lg overflow-hidden bg-white ring-1 ring-slate-200 w-[750px] shrink-0 my-8 mx-auto">
                    <img
                      src={viewMode === 'heatmap' ? result.heatmap_image : preview!}
                      alt="Analysis Result"
                      className="h-auto block w-full"
                      id="analyzed-image"
                    />
                  </div>
                </div>
              </div>

              {/* Right Column: Dynamic Content */}
              <div className="w-80 lg:w-96 flex flex-col gap-4 h-[calc(100vh-8rem)] overflow-hidden shrink-0">
                <div className="bg-white rounded-2xl border border-slate-200 shadow-lg flex flex-col h-full overflow-hidden">

                  {/* Header based on Tab */}
                  <div className="p-5 border-b border-slate-100 bg-slate-50/50">
                    {activeTab === 'flow' && (
                      <>
                        <h3 className="font-bold text-slate-900 text-lg flex items-center gap-2">
                          <TrendingDown className="w-5 h-5 text-indigo-600" />
                          시선 흐름 & 이탈률
                        </h3>
                        <p className="text-xs text-slate-500 mt-1">고객의 시선이 머무는 순서와 이탈 위험도입니다.</p>
                      </>
                    )}
                    {activeTab === 'issues' && (
                      <>
                        <h3 className="font-bold text-red-700 text-lg flex items-center gap-2">
                          <AlertCircle className="w-5 h-5 text-red-500" />
                          발견된 문제점
                        </h3>
                        <p className="text-xs text-slate-500 mt-1">구매 전환을 방해하는 요소들입니다.</p>
                      </>
                    )}
                    {activeTab === 'suggestions' && (
                      <>
                        <h3 className="font-bold text-emerald-700 text-lg flex items-center gap-2">
                          <CheckCircle className="w-5 h-5 text-emerald-500" />
                          개선 제안 (AI)
                        </h3>
                        <p className="text-xs text-slate-500 mt-1">전환율 상승을 위한 구체적인 조언입니다.</p>
                      </>
                    )}
                  </div>

                  <div className="flex-1 overflow-y-auto p-4 custom-scrollbar space-y-4">
                    {activeTab === 'flow' && (
                      <div className="space-y-2">
                        {result.saliency_points.map((point: SaliencyPoint, i: number) => {
                          const isHighRisk = point.drop_off_risk === 'High';
                          const isMediumRisk = point.drop_off_risk === 'Medium';

                          return (
                            <div
                              key={i}
                              onClick={() => handlePointClick(point)}
                              className={cn(
                                "p-3 rounded-xl border transition-all hover:shadow-md flex items-start gap-3 cursor-pointer group",
                                isHighRisk ? "bg-red-50 border-red-100 hover:bg-red-100" :
                                  isMediumRisk ? "bg-yellow-50 border-yellow-100 hover:bg-yellow-100" : "bg-green-50 border-green-100 hover:bg-green-100"
                              )}
                            >
                              <div className={cn(
                                "w-6 h-6 rounded-full flex items-center justify-center text-[10px] font-bold border shrink-0 mt-0.5",
                                isHighRisk ? "bg-red-500 text-white border-red-600" :
                                  isMediumRisk ? "bg-yellow-400 text-black border-yellow-500" : "bg-green-500 text-white border-green-600"
                              )}>
                                {i + 1}
                              </div>

                              <div className="flex-1 min-w-0">
                                <div className="flex justify-between items-start">
                                  <p className="text-sm font-bold text-slate-900 leading-tight">{point.label || `Point ${i + 1}`}</p>
                                </div>

                                {point.drop_off_reason && (
                                  <p className="text-xs text-slate-600 mt-1 leading-relaxed break-keep">
                                    {point.drop_off_reason}
                                  </p>
                                )}

                                <div className="flex items-center gap-2 mt-1.5 flex-wrap">
                                  <span className="text-[10px] text-slate-400">집중도 {(point.score * 100).toFixed(0)}%</span>
                                  {isHighRisk && (
                                    <span className="text-xs font-bold text-red-600 bg-red-100 px-1.5 py-0.5 rounded-full">⚠️ 이탈 위험</span>
                                  )}
                                  {isMediumRisk && (
                                    <span className="text-xs font-medium text-yellow-700 bg-yellow-100 px-1.5 py-0.5 rounded-full">주의</span>
                                  )}
                                  {!isHighRisk && !isMediumRisk && (
                                    <span className="text-xs font-medium text-green-600 bg-green-100 px-1.5 py-0.5 rounded-full">안전</span>
                                  )}
                                </div>
                              </div>
                            </div>
                          )
                        })}
                      </div>
                    )}

                    {activeTab === 'issues' && (
                      <ul className="space-y-3">
                        {result.analysis.issues.map((issue: string, i: number) => (
                          <li key={i} className="flex gap-3 text-sm text-slate-700 bg-red-50 p-4 rounded-xl border border-red-100">
                            <span className="text-red-500 font-bold shrink-0">•</span>
                            {issue}
                          </li>
                        ))}
                      </ul>
                    )}

                    {activeTab === 'suggestions' && (
                      <ul className="space-y-3">
                        {result.analysis.suggestions.map((tip: string, i: number) => (
                          <li key={i} className="flex gap-3 text-sm text-slate-700 bg-emerald-50 p-4 rounded-xl border border-emerald-100">
                            <ArrowRight className="w-4 h-4 text-emerald-600 mt-0.5 shrink-0" />
                            {tip}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>

                  <div className="p-4 border-t border-slate-100 bg-slate-50">
                    <button
                      onClick={() => { setResult(null); setFile(null); setPreview(null); setProgress(0); }}
                      className="w-full py-3 rounded-xl bg-white border border-slate-200 hover:border-indigo-500 hover:text-indigo-600 text-slate-600 shadow-sm transition-all text-sm font-bold"
                    >
                      새로운 이미지 분석
                    </button>
                  </div>
                </div>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </main >
  );
}