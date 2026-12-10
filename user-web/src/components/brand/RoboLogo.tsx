import { cn } from '@/lib/utils';

interface LogoProps {
	/** Rendered height in pixels. Width follows the asset's aspect ratio. */
	size?: number;
	className?: string;
	/** Alt text. Defaults to the product name. */
	alt?: string;
}

/**
 * The RoBo icon mark (the carrot-shaped "R").
 *
 * Uses the transparent two-tone SVG so it reads correctly on both the
 * light app chrome and dark surfaces without a backing plate.
 */
export function RoboMark({ size = 32, className, alt = 'RoBo' }: LogoProps) {
	return (
		<img
			src="/brand/robo-mark-2tone.svg"
			alt={alt}
			style={{ width: size, height: size }}
			className={cn('block select-none', className)}
			draggable={false}
		/>
	);
}

/**
 * The RoBo horizontal wordmark, for login and landing surfaces.
 *
 * The asset is 900×400; the default height keeps the lockup compact
 * without cropping.
 */
export function RoboWordmark({ size = 40, className, alt = 'RoBo' }: LogoProps) {
	return (
		<img
			src="/brand/robo-wordmark-transparent.svg"
			alt={alt}
			style={{ height: size, width: 'auto' }}
			className={cn('block select-none', className)}
			draggable={false}
		/>
	);
}
