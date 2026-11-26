import type { DownloadFile } from "../api/types";

/** Hands a file to the browser's normal "save" flow. */
export function saveFile({ filename, content }: DownloadFile): void {
  const url = URL.createObjectURL(content);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  // Give the browser a moment to start the download before the URL is released.
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
