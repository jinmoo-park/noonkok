"use client";

import React, { useState, useRef } from 'react';
import { Upload, AlertCircle, Zap, Image as ImageIcon } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';

interface UploadInteractiveProps {
  file: File | null;
  preview: string | null;
  isCompressing: boolean;
  isAnalyzing: boolean;
  progress: number;
  onFileChange: (e: React.ChangeEvent<HTMLInputElement>) => void;
  onAnalyze: () => void;
  onReset: () => void;
}

export default function UploadInteractive({
  file,
  preview,
  isCompressing,
  isAnalyzing,
  progress,
  onFileChange,
  onAnalyze,
  onReset,
}: UploadInteractiveProps) {
  const [isDragging, setIsDragging] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(true);
  };

  const handleDragLeave = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
    
    const droppedFile = e.dataTransfer.files[0];
    if (droppedFile && droppedFile.type.startsWith('image/')) {
      // Create a FileList-like object using DataTransfer if available
      let fileList: FileList;
      if (typeof DataTransfer !== 'undefined') {
        const dataTransfer = new DataTransfer();
        dataTransfer.items.add(droppedFile);
        fileList = dataTransfer.files;
      } else {
        // Fallback: create a minimal FileList-like object
        fileList = {
          0: droppedFile,
          length: 1,
          item: (index: number) => index === 0 ? droppedFile : null,
          [Symbol.iterator]: function* () { yield droppedFile; }
        } as FileList;
      }
      
      // Create a synthetic event
      const syntheticEvent = {
        target: {
          files: fileList
        }
      } as unknown as React.ChangeEvent<HTMLInputElement>;
      onFileChange(syntheticEvent);
    }
  };

  const handleClick = () => {
    fileInputRef.current?.click();
  };

  return (
    <div
      className={`
        w-full p-8 rounded-2xl border-2 border-dashed transition-all cursor-pointer group relative overflow-hidden
        ${isDragging 
          ? 'border-indigo-500 bg-indigo-50 scale-[1.02] shadow-2xl' 
          : 'border-slate-300 bg-slate-50/50 hover:border-indigo-400 hover:bg-indigo-50/30 hover:shadow-lg'
        }
      `}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      onClick={handleClick}
    >
      <input
        ref={fileInputRef}
        type="file"
        accept="image/*"
        onChange={onFileChange}
        className="hidden"
      />

      <AnimatePresence>
        {isDragging && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="absolute inset-0 bg-indigo-500/10 backdrop-blur-sm z-0"
          />
        )}
      </AnimatePresence>

      {!preview ? (
        <div className="relative flex flex-col items-center gap-6 py-12">
          <motion.div
            className="relative"
            animate={isDragging ? { scale: 1.2, rotate: 10 } : { scale: 1, rotate: 0 }}
            transition={{ type: "spring", stiffness: 300 }}
          >
            <div className={`
              w-24 h-24 rounded-2xl flex items-center justify-center transition-all
              ${isDragging 
                ? 'bg-indigo-500 shadow-xl shadow-indigo-500/50' 
                : 'bg-white group-hover:bg-indigo-100 shadow-md'
              }
            `}>
              {isDragging ? (
                <ImageIcon className="w-12 h-12 text-white" />
              ) : (
                <Upload className={`w-12 h-12 transition-colors ${isDragging ? 'text-white' : 'text-indigo-600 group-hover:text-indigo-700'}`} />
              )}
            </div>
            {isDragging && (
              <motion.div
                className="absolute -inset-2 border-4 border-indigo-400 rounded-2xl"
                animate={{ rotate: 360 }}
                transition={{ duration: 2, repeat: Infinity, ease: "linear" }}
              />
            )}
          </motion.div>
          
          <div className="space-y-2 text-center">
            <motion.p
              className="font-bold text-slate-900 text-xl"
              animate={isDragging ? { scale: 1.05 } : { scale: 1 }}
            >
              {isDragging ? '여기에 놓으세요!' : isCompressing ? '이미지 최적화 중...' : '이미지를 드래그하거나 클릭하세요'}
            </motion.p>
            <p className="text-sm text-slate-600">
              {isCompressing ? '잠시만 기다려주세요' : 'JPG, PNG 파일 지원 (자동 최적화)'}
            </p>
          </div>

          {!isDragging && (
            <motion.div
              className="flex gap-2 text-xs text-slate-500"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.3 }}
            >
              <span className="px-3 py-1 bg-white rounded-full border border-slate-200">드래그 앤 드롭</span>
              <span className="px-3 py-1 bg-white rounded-full border border-slate-200">또는 클릭</span>
            </motion.div>
          )}
        </div>
      ) : (
        <div className="relative w-full flex flex-col items-center gap-6">
          <motion.div
            className="relative w-full max-h-[400px] overflow-hidden rounded-xl shadow-xl border-2 border-indigo-200"
            initial={{ scale: 0.9, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            transition={{ type: "spring", stiffness: 300 }}
          >
            <img src={preview} alt="Preview" className="w-full h-full object-contain bg-slate-50" />
            <motion.button
              onClick={(e) => {
                e.stopPropagation();
                onReset();
              }}
              className="absolute top-3 right-3 bg-white/90 backdrop-blur-sm text-slate-700 p-2 rounded-full hover:bg-red-50 hover:text-red-600 transition-all shadow-lg border border-slate-200"
              whileHover={{ scale: 1.1, rotate: 90 }}
              whileTap={{ scale: 0.9 }}
            >
              <AlertCircle className="w-5 h-5" />
            </motion.button>
          </motion.div>

          {isAnalyzing ? (
            <motion.div
              className="w-full space-y-3 bg-white rounded-xl p-5 shadow-lg border border-slate-200"
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
            >
              <div className="flex justify-between text-sm font-bold text-indigo-600">
                <span>AI 분석 중...</span>
                <span>{progress}%</span>
              </div>
              <div className="w-full h-3 bg-slate-100 rounded-full overflow-hidden">
                <motion.div
                  className="h-full bg-gradient-to-r from-indigo-500 via-purple-500 to-pink-500 rounded-full"
                  initial={{ width: 0 }}
                  animate={{ width: `${progress}%` }}
                  transition={{ duration: 0.5 }}
                />
              </div>
              <p className="text-xs text-slate-500 text-center">잠시만 기다려주세요. 상세페이지를 분석하고 있습니다.</p>
            </motion.div>
          ) : (
            <motion.button
              onClick={(e) => {
                e.stopPropagation();
                onAnalyze();
              }}
              className="w-full py-4 bg-gradient-to-r from-indigo-600 to-purple-600 hover:from-indigo-700 hover:to-purple-700 text-white rounded-xl font-bold text-lg shadow-xl shadow-indigo-500/30 transition-all flex items-center justify-center gap-2"
              whileHover={{ scale: 1.02, y: -2 }}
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

