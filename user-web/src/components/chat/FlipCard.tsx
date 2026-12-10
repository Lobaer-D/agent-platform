import { motion, AnimatePresence, useReducedMotion } from 'framer-motion';
import React from 'react';

interface FlipCardProps {
	visible: boolean;
	children: React.ReactNode;
	className?: string;
}

/**
 * The flip card component.
 */
export const FlipCard: React.FC<FlipCardProps> = ({ visible, children, className }) => {
	const reduceMotion = useReducedMotion();
	return (
		<div style={{ perspective: '800px', perspectiveOrigin: '50% 100%' }} className={className}>
			<AnimatePresence mode="wait">
				{visible && (
					<motion.div
						key="flip-card"
						initial={reduceMotion ? { opacity: 0 } : { rotateX: -90, opacity: 0 }}
						animate={reduceMotion ? { opacity: 1 } : { rotateX: 0, opacity: 1 }}
						exit={reduceMotion ? { opacity: 0 } : { rotateX: 90, opacity: 0 }}
						transition={{
							duration: reduceMotion ? 0.12 : 0.45,
							ease: [0.34, 1.2, 0.64, 1],
						}}
						style={{
							transformOrigin: 'bottom center',
							transformStyle: 'preserve-3d',
							willChange: 'transform, opacity',
						}}
					>
						{children}
					</motion.div>
				)}
			</AnimatePresence>
		</div>
	);
};
