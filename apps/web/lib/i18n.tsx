"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

export type Lang = "vi" | "en";

const dict = {
  vi: {
    tagline: "Một chỗ xử lý mọi file. Riêng tư, chạy trên máy của bạn.",
    drop: "Thả file vào đây hoặc bấm để chọn",
    dropHint: "File tự xoá sau 1 giờ.",
    uploading: "Đang tải lên",
    operation: "Thao tác",
    params: "Tuỳ chọn",
    run: "Chạy",
    cancel: "Huỷ và xoá",
    download: "Tải về",
    deleteNow: "Xoá ngay",
    status_queued: "Đang chờ",
    status_running: "Đang xử lý",
    status_succeeded: "Hoàn tất",
    status_failed: "Lỗi",
    status_cancelled: "Đã huỷ",
    status_expired: "Đã hết hạn",
    mismatch: "Đuôi file không khớp nội dung",
    noOps: "Chưa có thao tác nào được đăng ký.",
    connLost: "Mất kết nối với máy chủ.",
    files: "File",
    dark: "Giao diện tối",
    pagesKept: "trang được giữ",
    reset: "Đặt lại",
    page: "Trang",
    moveLeft: "Chuyển sang trái",
    moveRight: "Chuyển sang phải",
    rotateLeft: "Xoay trái",
    rotateRight: "Xoay phải",
    duplicate: "Nhân đôi trang",
    remove: "Xoá trang",
    moveUp: "Lên",
    moveDown: "Xuống",
    removeFile: "Bỏ file",
    pagesShort: "trang",
    encrypted: "Có mật khẩu: hãy dùng “Gỡ mật khẩu” trước",
    noApplicable: "Không có thao tác nào phù hợp với các file đã chọn.",
    batchHint: "Áp dụng riêng cho từng file; nhiều kết quả sẽ được tải về dưới dạng ZIP.",
    mergeOrder: "Thứ tự file = thứ tự gộp. Với “Chèn ảnh”, hãy đặt PDF trước, ảnh sau.",
    qualityNote: "Kết quả",
    signInGoogle: "Đăng nhập bằng Google",
    signOut: "Đăng xuất",
    signInTitle: "Đăng nhập để bắt đầu",
    signInWhy: "Mỗi tài khoản có không gian riêng: chỉ bạn thấy file và lịch sử của mình.",
    login_failed: "Đăng nhập không thành công. Hãy thử lại.",
    login_cancelled: "Bạn đã huỷ đăng nhập.",
    login_not_allowed: "Tài khoản Google này chưa được cấp quyền dùng KONVERT.",
  },
  en: {
    tagline: "One place for every file. Private, runs on your own machine.",
    drop: "Drop files here or click to choose",
    dropHint: "Files are deleted after 1 hour.",
    uploading: "Uploading",
    operation: "Operation",
    params: "Options",
    run: "Run",
    cancel: "Cancel and delete",
    download: "Download",
    deleteNow: "Delete now",
    status_queued: "Queued",
    status_running: "Processing",
    status_succeeded: "Done",
    status_failed: "Failed",
    status_cancelled: "Cancelled",
    status_expired: "Expired",
    mismatch: "File extension does not match its content",
    noOps: "No operations are registered yet.",
    connLost: "Lost connection to the server.",
    files: "Files",
    dark: "Dark mode",
    pagesKept: "pages kept",
    reset: "Reset",
    page: "Page",
    moveLeft: "Move left",
    moveRight: "Move right",
    rotateLeft: "Rotate left",
    rotateRight: "Rotate right",
    duplicate: "Duplicate page",
    remove: "Delete page",
    moveUp: "Up",
    moveDown: "Down",
    removeFile: "Remove file",
    pagesShort: "pages",
    encrypted: "Password-protected: use “Remove password” first",
    noApplicable: "No operation fits the selected files.",
    batchHint: "Applied to each file separately; several results download as a ZIP.",
    mergeOrder: "File order = merge order. For “Stamp image”, put the PDF first and the image second.",
    qualityNote: "Result",
    signInGoogle: "Sign in with Google",
    signOut: "Sign out",
    signInTitle: "Sign in to start",
    signInWhy: "Every account has its own space: only you see your files and history.",
    login_failed: "Signing in did not work. Please try again.",
    login_cancelled: "Signing in was cancelled.",
    login_not_allowed: "This Google account is not allowed to use KONVERT.",
  },
} as const;

export type Key = keyof (typeof dict)["en"];

type Ctx = { lang: Lang; setLang: (l: Lang) => void; t: (k: Key) => string };
const I18n = createContext<Ctx>({ lang: "en", setLang: () => {}, t: (k) => dict.en[k] });

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>("en");
  useEffect(() => {
    const saved = localStorage.getItem("lang") as Lang | null;
    setLangState(saved ?? (navigator.language.startsWith("vi") ? "vi" : "en"));
  }, []);
  const setLang = (l: Lang) => {
    localStorage.setItem("lang", l);
    document.documentElement.lang = l;
    setLangState(l);
  };
  return <I18n.Provider value={{ lang, setLang, t: (k) => dict[lang][k] }}>{children}</I18n.Provider>;
}

export const useI18n = () => useContext(I18n);
