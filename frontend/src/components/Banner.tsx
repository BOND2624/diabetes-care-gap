import type { ReactNode } from "react";
import { Icon, type IconName } from "./Icon";

interface BannerProps {
  variant: "info" | "success" | "warning" | "error";
  children: ReactNode;
}

const ICONS: Record<BannerProps["variant"], IconName> = {
  info: "info",
  success: "success",
  warning: "warning",
  error: "error",
};

/** Warnings and errors interrupt screen readers (alert); info and success wait (status). */
export function Banner({ variant, children }: BannerProps) {
  const role = variant === "warning" || variant === "error" ? "alert" : "status";
  return (
    <div className={`banner banner-${variant}`} role={role}>
      <Icon name={ICONS[variant]} className="icon banner-icon" />
      <div className="banner-body">{children}</div>
    </div>
  );
}
