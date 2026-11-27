import { forwardRef, type ReactNode, useState, useRef } from 'react';
import { clsx } from 'clsx';

export interface TooltipProps {
  content: ReactNode;
  children: ReactNode;
  position?: 'top' | 'bottom' | 'left' | 'right';
  delay?: number;
  className?: string;
}

export const Tooltip = forwardRef<HTMLDivElement, TooltipProps>(
  ({ content, children, position = 'top', delay = 200, className, ...props }, ref) => {
    const [isVisible, setIsVisible] = useState(false);
    const timeoutRef = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
    const contentRef = useRef<HTMLDivElement>(null);

    const showTooltip = () => {
      timeoutRef.current = setTimeout(() => setIsVisible(true), delay);
    };

    const hideTooltip = () => {
      if (timeoutRef.current) clearTimeout(timeoutRef.current);
      setIsVisible(false);
    };

    const positions = {
      top: 'bottom-full left-1/2 -translate-x-1/2 mb-2',
      bottom: 'top-full left-1/2 -translate-x-1/2 mt-2',
      left: 'right-full top-1/2 -translate-y-1/2 mr-2',
      right: 'left-full top-1/2 -translate-y-1/2 ml-2',
    };

    const arrows = {
      top: 'top-full left-1/2 -translate-x-1/2 border-t-[5px] border-transparent border-t-white',
      bottom: 'bottom-full left-1/2 -translate-x-1/2 border-b-[5px] border-transparent border-b-white',
      left: 'left-full top-1/2 -translate-y-1/2 border-l-[5px] border-transparent border-l-white',
      right: 'right-full top-1/2 -translate-y-1/2 border-r-[5px] border-transparent border-r-white',
    };

    return (
      <div ref={ref} className={clsx('relative inline-block', className)} onMouseEnter={showTooltip} onMouseLeave={hideTooltip} {...props}>
        {children}
        {isVisible && (
          <div
            ref={contentRef}
            className={clsx(
              'absolute z-50 px-2 py-1 text-xs font-medium text-white bg-dark-900 rounded shadow-lg whitespace-nowrap animate-fade-in',
              positions[position]
            )}
            role="tooltip"
          >
            {content}
            <div className={clsx('absolute w-0 h-0 border-[5px] border-transparent', arrows[position])} />
          </div>
        )}
      </div>
    );
  }
);

Tooltip.displayName = 'Tooltip';