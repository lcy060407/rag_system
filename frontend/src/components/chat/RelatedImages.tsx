"use client";

import { useEffect, useId, useState } from "react";
import { authorizedFetch } from "@/lib/api";
import type { RelatedImage } from "@/types/chat";

type RelatedImagesProps = {
  images?: RelatedImage[];
};

type RelatedImageInlineCardProps = {
  image: RelatedImage;
};

type RelatedImagePreviewProps = {
  image: RelatedImage;
  className: string;
};

export function RelatedImages({ images }: RelatedImagesProps) {
  const [expanded, setExpanded] = useState(false);
  const galleryId = useId();
  const { selectedImage, setSelectedImage } = useImageLightbox();

  if (!images?.length) return null;

  return (
    <section className="related-images" aria-label="相关图片">
      <button
        type="button"
        className="message-citations-heading citation-toggle"
        aria-expanded={expanded}
        aria-controls={galleryId}
        onClick={() => setExpanded(!expanded)}
      >
        <span>{expanded ? "收起相关图片" : "展开相关图片"}</span>
        <strong aria-label={`${images.length} 张图片`}>{images.length}</strong>
      </button>
      <div id={galleryId} hidden={!expanded}>
        {expanded && (
          <div className="related-image-grid">
            {images.map((image) => (
              <button
                type="button"
                className="related-image-card"
                key={`${image.documentId}-${image.imageId}`}
                onClick={() => setSelectedImage(image)}
              >
                <ImagePreview image={image} className="related-image-thumbnail" />
                <span className="related-image-meta">
                  来源：{image.documentName || image.documentId}
                  {typeof image.page === "number" ? ` · 第 ${image.page} 页` : ""}
                </span>
              </button>
            ))}
          </div>
        )}
      </div>

      <ImageLightbox image={selectedImage} onClose={() => setSelectedImage(null)} />
    </section>
  );
}

export function RelatedImageInlineCard({ image }: RelatedImageInlineCardProps) {
  const { selectedImage, setSelectedImage } = useImageLightbox();

  return (
    <>
      <button
        type="button"
        className="inline-image-card"
        onClick={() => setSelectedImage(image)}
      >
        <ImagePreview image={image} className="inline-image-preview" />
        <span className="inline-image-body">
          <span className="inline-image-meta">
            来源：{image.documentName || image.documentId}
            {typeof image.page === "number" ? ` · 第 ${image.page} 页` : ""}
          </span>
        </span>
      </button>
      <ImageLightbox image={selectedImage} onClose={() => setSelectedImage(null)} />
    </>
  );
}

function useImageLightbox() {
  const [selectedImage, setSelectedImage] = useState<RelatedImage | null>(null);

  useEffect(() => {
    if (!selectedImage) return;

    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setSelectedImage(null);
      }
    }

    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [selectedImage]);

  return { selectedImage, setSelectedImage };
}

function ImageLightbox({
  image,
  onClose,
}: {
  image: RelatedImage | null;
  onClose: () => void;
}) {
  if (!image) return null;

  return (
    <div
      className="image-lightbox"
      role="presentation"
      onClick={(event) => {
        if (event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        className="image-lightbox-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="图片预览"
      >
        <button
          type="button"
          className="image-lightbox-close"
          aria-label="关闭图片预览"
          onClick={onClose}
        >
          ×
        </button>
        <ImagePreview image={image} className="image-lightbox-image" />
        <div className="image-lightbox-meta">
          <span>
            来源：{image.documentName || image.documentId}
            {typeof image.page === "number" ? ` · 第 ${image.page} 页` : ""}
          </span>
        </div>
      </div>
    </div>
  );
}

function ImagePreview({ image, className }: RelatedImagePreviewProps) {
  const [objectUrl, setObjectUrl] = useState("");
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let nextObjectUrl = "";
    setObjectUrl("");
    setFailed(false);
    async function loadImage() {
      try {
        const response = await authorizedFetch(image.url);
        if (!response.ok) throw new Error("图片加载失败");
        const blob = await response.blob();
        nextObjectUrl = URL.createObjectURL(blob);
        if (cancelled) {
          URL.revokeObjectURL(nextObjectUrl);
          return;
        }
        setObjectUrl(nextObjectUrl);
      } catch {
        if (!cancelled) setFailed(true);
      }
    }
    void loadImage();
    return () => {
      cancelled = true;
      if (nextObjectUrl) URL.revokeObjectURL(nextObjectUrl);
    };
  }, [image.url]);

  if (failed) {
    return (
      <span className={`${className} related-image-placeholder`}>
        图片加载失败
      </span>
    );
  }
  if (!objectUrl) {
    return <span className={`${className} related-image-placeholder`}>图片加载中…</span>;
  }

  return (
    // Runtime images are loaded with Authorization and exposed only as local blob URLs.
    // eslint-disable-next-line @next/next/no-img-element
    <img
      className={className}
      src={objectUrl}
      alt={image.caption || image.documentName || image.documentId}
      loading="lazy"
      onError={() => setFailed(true)}
    />
  );
}
