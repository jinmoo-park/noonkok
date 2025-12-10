"use client";

import React from 'react';
import { Upload, AlertCircle, Zap } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';

interface UploadMinimalProps {
  file: File | null;
  preview: string | null;
  isCompressing: boolean;
  isAnalyzing: boolean;
  progress: number;
  onFileChange: (e: React.ChangeEvent<HTMLInputElement>) => void;
  onAnalyze: () => void;
  onReset: () => void;
}

export default function UploadMinimal({
  file,
  preview,
  isCompressing,
  isAnalyzing,
  progress,
  onFileChange,
  onAnalyze,
  onReset,
}: UploadMinimalProps) {
  // 진행 단계별 메시지
  const getAnalysisStep = (progress: number): string => {
    if (progress < 20) return '모델 로딩 중';
    if (progress < 40) return '이미지 분할 처리 중';
    if (progress < 60) return '이미지 요소 인식 중';
    if (progress < 80) return 'AI 시선 분석 중';
    return '결과 리포트 생성 중';
  };

  return (
    <div className="w-full p-12 bg-white rounded-lg border border-slate-100 hover:border-indigo-200 hover:shadow-sm transition-all cursor-pointer group relative overflow-hidden">
      {!preview ? (
        <>
          <input
            type="file"
            accept="image/*"
            onChange={onFileChange}
            className="absolute inset-0 opacity-0 cursor-pointer z-10"
          />
          <div className="flex flex-col items-center gap-6 py-10">
            <motion.div
              className="w-24 h-24 rounded-full bg-gradient-to-br from-indigo-50 to-purple-50 flex items-center justify-center group-hover:from-indigo-100 group-hover:to-purple-100 transition-colors"
              whileHover={{ scale: 1.05 }}
              transition={{ type: "spring", stiffness: 300 }}
            >
              <Upload className="w-12 h-12 text-indigo-500 group-hover:text-indigo-600 transition-colors" />
            </motion.div>
            <div className="space-y-3 text-center">
              <p className="font-light text-slate-900 text-xl tracking-tight">
                {isCompressing ? '이미지 최적화 중...' : '이미지를 업로드하세요'}
              </p>
              <p className="text-sm text-slate-400 font-light">
                {isCompressing ? '잠시만 기다려주세요' : 'JPG, PNG 파일 지원'}
              </p>
            </div>
          </div>
        </>
      ) : (
        <div className="relative w-full flex flex-col items-center gap-6">
          <div className="relative w-full max-h-[400px] overflow-hidden rounded-lg border border-slate-100 bg-slate-50">
            <img src={preview} alt="Preview" className="w-full h-full object-contain" />
            <button
              onClick={onReset}
              className="absolute top-4 right-4 bg-white/95 backdrop-blur-sm text-slate-500 p-2.5 rounded-full hover:bg-red-50 hover:text-red-600 transition-all border border-slate-200"
            >
              <AlertCircle className="w-4 h-4 rotate-45" />
            </button>
          </div>

          {isAnalyzing ? (
            <div className="w-full space-y-4">
              <div className="flex justify-between items-center text-sm min-h-[20px]">
                <AnimatePresence mode="wait">
                  <motion.span
                    key={getAnalysisStep(progress)}
                    initial={{ opacity: 0, y: -5 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0, y: 5 }}
                    transition={{ duration: 0.3 }}
                    className="font-medium text-slate-700"
                  >
                    {getAnalysisStep(progress)}
                  </motion.span>
                </AnimatePresence>
                <span className="font-medium text-indigo-600">{progress}%</span>
              </div>
              <div className="w-full h-1 bg-slate-100 rounded-full overflow-hidden">
                <motion.div
                  className="h-full bg-gradient-to-r from-indigo-500 to-purple-600 rounded-full"
                  initial={{ width: 0 }}
                  animate={{ width: `${progress}%` }}
                  transition={{ duration: 0.5 }}
                />
              </div>
              <p className="text-xs text-slate-400 text-center font-light">잠시만 기다려주세요</p>
            </div>
          ) : (
            <motion.button
              onClick={onAnalyze}
              className="w-full py-5 bg-gradient-to-r from-indigo-600 to-purple-600 hover:from-indigo-700 hover:to-purple-700 text-white rounded-lg font-light text-base transition-all flex items-center justify-center gap-2 tracking-tight shadow-sm shadow-indigo-500/20"
              whileHover={{ scale: 1.01 }}
              whileTap={{ scale: 0.99 }}
            >
              <Zap className="w-4 h-4" />
              분석 시작하기
            </motion.button>
          )}
        </div>
      )}
    </div>
  );
}

