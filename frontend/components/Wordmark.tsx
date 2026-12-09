import Image from "next/image";
import { cn } from "@/lib/cn";

export function Wordmark({
  className,
  size = "md",
}: {
  className?: string;
  size?: "sm" | "md" | "lg";
}) {
  const sizes = {
    sm: "gap-2.5 text-[1.35rem]",
    md: "gap-2.5 text-2xl",
    lg: "gap-4 text-5xl sm:gap-5 sm:text-7xl",
  };
  const iconSizes = { sm: 34, md: 38, lg: 64 };
  return (
    <span
      className={cn("inline-flex items-center font-display font-semibold leading-none tracking-tight text-ink", sizes[size], className)}
    >
      <Image src="/icon.svg" width={iconSizes[size]} height={iconSizes[size]} alt="" unoptimized />
      Odyssey
    </span>
  );
}
