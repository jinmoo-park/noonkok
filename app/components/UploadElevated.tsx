"use client";

import React from 'react';
import { Upload, AlertCircle, Zap } from 'lucide-react';
import { motion } from 'framer-motion';

interface UploadElevatedProps {
  file: File | null;
  preview: string | null;
  isCompressing: boolean;
  isAnalyzing: boolean;
  progress: number;
  onFileChange: (e: React.ChangeEvent<HTMLInputElement>) => void;
  onAnalyze: () => void;
  onReset: () => void;
}

export default function UploadElevated({
  file,
  preview,
  isCompressing,
  isAnalyzing,
  progress,
  onFileChange,
  onAnalyze,
  onReset,
}: UploadElevatedProps) {
  return (
    <motion.div
      className="w-full p-10 bg-gradient-to-br from-slate-50 to-white rounded-3xl border border-slate-200/50 shadow-2xl hover:shadow-3xl transition-all cursor-pointer group relative overflow-hidden"
      whileHover={{ y: -4 }}
      transition={{ type: "spring", stiffness: 300 }}
    >
      <div className="absolute inset-0 bg-gradient-to-br from-indigo-50/0 via-purple-50/0 to-pink-50/0 group-hover:from-indigo-50/50 group-hover:via-purple-50/30 group-hover:to-pink-50/50 transition-all duration-500" />
      
      {!preview ? (
        <>
          <input
            type="file"
            accept="image/*"
            onChange={onFileChange}
            className="absolute inset-0 opacity-0 cursor-pointer z-10"
          />
          <div className="relative flex flex-col items-center gap-8 py-16">
            <motion.div
              className="w-28 h-28 bg-gradient-to-br from-indigo-500 to-purple-600 rounded-3xl flex items-center justify-center shadow-xl shadow-indigo-500/30"
              whileHover={{ scale: 1.1, rotate: 5 }}
              transition={{ type: "spring", stiffness: 300 }}
            >
              <Upload className="w-14 h-14 text-white" />
            </motion.div>
            <div className="space-y-3 text-center">
              <p className="font-bold text-slate-900 text-2xl">
                {isCompressing ? '이미지 최적화 중...' : '이미지를 업로드하세요'}
              </p>
              <p className="text-base text-slate-600">
                {isCompressing ? '잠시만 기다려주세요' : 'JPG, PNG 파일 지원 (자동 최적화)'}
              </p>
            </div>
            <div className="absolute inset-0 border-2 border-dashed border-slate-300 rounded-3xl group-hover:border-indigo-400 transition-colors" />
          </div>
        </>
      ) : (
        <div className="relative w-full flex flex-col items-center gap-6">
          <div className="relative w-full max-h-[400px] overflow-hidden rounded-2xl shadow-2xl border-2 border-slate-200">
            <img src={preview} alt="Preview" className="w-full h-full object-contain bg-gradient-to-br from-slate-50 to-white" />
            <motion.button
              onClick={onReset}
              className="absolute top-4 right-4 bg-white/95 backdrop-blur-sm text-slate-700 p-2.5 rounded-full hover:bg-red-50 hover:text-red-600 transition-all shadow-lg border border-slate-200"
              whileHover={{ scale: 1.1 }}
              whileTap={{ scale: 0.9 }}
            >
              <AlertCircle className="w-5 h-5 rotate-45" />
            </motion.button>
          </div>

          {isAnalyzing ? (
            <div className="w-full space-y-4 bg-white rounded-2xl p-6 shadow-lg border border-slate-200">
              <div className="flex justify-between text-sm font-bold text-indigo-600">
                <span>AI 분석 중...</span>
                <span>{progress}%</span>
              </div>
              <div className="w-full h-3 bg-slate-100 rounded-full overflow-hidden shadow-inner">
                <motion.div
                  className="h-full bg-gradient-to-r from-indigo-500 to-purple-600 rounded-full shadow-sm"
                  initial={{ width: 0 }}
                  animate={{ width: `${progress}%` }}
                  transition={{ duration: 0.5 }}
                />
              </div>
              <p className="text-xs text-slate-500 text-center">잠시만 기다려주세요. 상세페이지를 분석하고 있습니다.</p>
            </div>
          ) : (
            <motion.button
              onClick={onAnalyze}
              className="w-full py-5 bg-gradient-to-r from-indigo-600 to-purple-600 hover:from-indigo-700 hover:to-purple-700 text-white rounded-2xl font-bold text-lg shadow-xl shadow-indigo-500/40 transition-all flex items-center justify-center gap-2"
              whileHover={{ scale: 1.02, boxShadow: "0 20px 25px -5px rgba(99, 102, 241, 0.4)" }}
              whileTap={{ scale: 0.98 }}
            >
              <Zap className="w-6 h-6" />
              분석 시작하기
            </motion.button>
          )}
        </div>
      )}
    </motion.div>
  );
}

