"use client";

import { useRef } from "react";
import { Button } from "@/components/ui/Button";

type UploadDropzoneProps = {
  disabled?: boolean;
  /** Non-administrators can read the shared library but cannot upload. */
  locked?: boolean;
  onUpload: (file: File) => void;
};

export function UploadDropzone({ disabled, locked, onUpload }: UploadDropzoneProps) {
  const inputRef = useRef<HTMLInputElement>(null);

  return (
    <section className="upload-zone">
      <input
        ref={inputRef}
        type="file"
        accept="application/pdf"
        hidden
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) onUpload(file);
          event.currentTarget.value = "";
        }}
      />
      <div>
        <h2>课程文档库</h2>
        <p className="muted">
          文档由管理员统一上传和解析，平台内所有用户共享使用；问答、画像、对话与错题仍按账号隔离。
        </p>
      </div>
      <Button
        type="button"
        variant="primary"
        disabled={disabled || locked}
        onClick={() => inputRef.current?.click()}
      >
        {locked ? "仅管理员可上传" : "上传 PDF"}
      </Button>
    </section>
  );
}
