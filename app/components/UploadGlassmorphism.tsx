"use client";

import React from 'react';
import { Upload, AlertCircle, Zap } from 'lucide-react';
import { motion } from 'framer-motion';

interface UploadGlassmorphismProps {
  file: File | null;
  preview: string | null;
  isCompressing: boolean;
  isAnalyzing: boolean;
  progress: number;
  onFileChange: (e: React.ChangeEvent<HTMLInputElement>) => void;
  onAnalyze: () => void;
  onReset: () => void;
}

export default function UploadGlassmorphism({
  file,
  preview,
  isCompressing,
  isAnalyzing,
  progress,
  onFileChange,
  onAnalyze,
  onReset,
}: UploadGlassmorphismProps) {
  return (
    <div className="w-full p-8 rounded-2xl bg-gradient-to-br from-indigo-500/10 via-purple-500/10 to-pink-500/10 backdrop-blur-xl border border-white/20 hover:border-white/30 transition-all cursor-pointer group relative overflow-hidden shadow-lg">
      <div className="absolute inset-0 bg-gradient-to-br from-indigo-500/5 to-purple-500/5 opacity-0 group-hover:opacity-100 transition-opacity" />
      
      {!preview ? (
        <>
          <input
            type="file"
            accept="image/*"
            onChange={onFileChange}
            className="absolute inset-0 opacity-0 cursor-pointer z-10"
          />
          <div className="relative flex flex-col items-center gap-6 py-12">
            <motion.div
              className="w-24 h-24 bg-gradient-to-br from-indigo-400/20 to-purple-400/20 rounded-2xl flex items-center justify-center backdrop-blur-sm border border-white/30"
              whileHover={{ scale: 1.1, rotate: 5 }}
              transition={{ type: "spring", stiffness: 300 }}
            >
              <Upload className="w-12 h-12 text-indigo-300 group-hover:text-white transition-colors" />
            </motion.div>
            <div className="space-y-2 text-center">
              <p className="font-bold text-white text-xl drop-shadow-lg">
                {isCompressing ? '이미지 최적화 중...' : '이미지를 업로드하세요'}
              </p>
              <p className="text-sm text-white/80 drop-shadow">
                {isCompressing ? '잠시만 기다려주세요' : 'JPG, PNG 파일 지원'}
              </p>
            </div>
            <div className="absolute inset-0 border-2 border-dashed border-white/20 rounded-2xl group-hover:border-white/40 transition-colors" />
          </div>
        </>
      ) : (
        <div className="relative w-full flex flex-col items-center gap-6">
          <div className="relative w-full max-h-[400px] overflow-hidden rounded-xl border-2 border-white/30 shadow-2xl backdrop-blur-sm bg-white/10">
            <img src={preview} alt="Preview" className="w-full h-full object-contain" />
            <button
              onClick={onReset}
              className="absolute top-3 right-3 bg-white/20 backdrop-blur-md text-white p-2 rounded-full hover:bg-white/30 transition-all shadow-lg border border-white/30"
            >
              <AlertCircle className="w-4 h-4 rotate-45" />
            </button>
          </div>

          {isAnalyzing ? (
            <div className="w-full space-y-3 bg-white/10 backdrop-blur-md rounded-xl p-4 border border-white/20">
              <div className="flex justify-between text-sm font-bold text-white">
                <span>AI 분석 중...</span>
                <span>{progress}%</span>
              </div>
              <div className="w-full h-3 bg-white/20 rounded-full overflow-hidden">
                <motion.div
                  className="h-full bg-gradient-to-r from-indigo-400 to-purple-400 rounded-full"
                  initial={{ width: 0 }}
                  animate={{ width: `${progress}%` }}
                  transition={{ duration: 0.5 }}
                />
              </div>
              <p className="text-xs text-white/80 text-center">상세페이지를 분석하고 있습니다.</p>
            </div>
          ) : (
            <motion.button
              onClick={onAnalyze}
              className="w-full py-4 bg-gradient-to-r from-indigo-500 to-purple-500 hover:from-indigo-600 hover:to-purple-600 text-white rounded-xl font-bold text-lg shadow-xl shadow-indigo-500/30 transition-all flex items-center justify-center gap-2 backdrop-blur-sm border border-white/20"
              whileHover={{ scale: 1.02 }}
              whileTap={{ scale: 0.98 }}
            >
              <Zap className="w-5 h-5" />
              분석 시작하기
            </motion.button>
          )}
        </div>
      )}
    </div>
  );
}

