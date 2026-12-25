// A row of choices where one is on. The surface behind the chosen one slides to the next.

import type { HTMLAttributes } from "react";
import { useGlide } from "../motion";

export function Switch({ className, ...rest }: HTMLAttributes<HTMLDivElement>) {
  const ref = useGlide<HTMLDivElement>();
  return <div ref={ref} role="group" className={`${className} glide`} {...rest} />;
}
