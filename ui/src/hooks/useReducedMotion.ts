import { useMediaQuery } from './useMediaQuery'

/** CSS can't pause SVG `<animateMotion>`, so components ask for the setting directly. */
export function useReducedMotion(): boolean {
  return useMediaQuery('(prefers-reduced-motion: reduce)')
}
