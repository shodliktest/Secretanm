import React from 'react';
import {
  AbsoluteFill,
  Audio,
  Sequence,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {z} from 'zod';

export const FPS = 30;
export const WIDTH = 1080;
export const HEIGHT = 1920;

export const COLOR_NAMES = ['white', 'yellow', 'blue', 'cyan', 'green', 'red'] as const;
const COLORS: Record<(typeof COLOR_NAMES)[number], string> = {
  white: '#f5f5f5',
  yellow: '#ffd54a',
  blue: '#5aa9ff',
  cyan: '#38bdf8',
  green: '#7ee787',
  red: '#ff6b6b',
};

// Props sxemasi: Remotion Studio'dagi "Default Props" panelida shu maydonlarni tahrirlash mumkin
export const lessonSchema = z.object({
  topic: z.string(),
  backgroundColor: z.string(),
  accentColor: z.string(),
  durationSec: z.number().positive(),
  audio: z.object({
    file: z.string().describe('public/ papkadagi audio fayl nomi'),
    volume: z.number().min(0).max(3),
    playbackRate: z.number().min(0.25).max(3).describe('1 = asl tezlik; >1 tezlashtiradi'),
    offsetSec: z.number().min(0).describe('audio boshlanadigan vaqt (s)'),
  }),
  scenes: z.array(
    z.object({
      start: z.number(),
      end: z.number(),
      title: z.string(),
      blocks: z.array(
        z.object({
          text: z.string(),
          color: z.enum(COLOR_NAMES),
        })
      ),
    })
  ),
});

export type LessonProps = z.infer<typeof lessonSchema>;

export const durationFor = (p: LessonProps): number => Math.max(1, Math.ceil(p.durationSec * FPS));

const SceneView: React.FC<{
  scene: LessonProps['scenes'][number];
  accent: string;
}> = ({scene, accent}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const titleIn = spring({frame, fps, config: {damping: 200}});

  return (
    <AbsoluteFill style={{padding: 70, justifyContent: 'flex-start', paddingTop: 260}}>
      <div
        style={{
          fontFamily: 'Georgia, serif',
          fontSize: 110,
          fontWeight: 800,
          color: accent,
          textAlign: 'center',
          opacity: titleIn,
          transform: `translateY(${(1 - titleIn) * 40}px)`,
          textShadow: '0 0 12px rgba(255,255,255,0.15)',
        }}
      >
        {scene.title}
      </div>
      <div style={{marginTop: 120, display: 'flex', flexDirection: 'column', gap: 56}}>
        {scene.blocks.map((block, i) => {
          const delay = Math.round(i * 0.6 * fps);
          const t = interpolate(frame - delay, [0, 12], [0, 1], {
            extrapolateLeft: 'clamp',
            extrapolateRight: 'clamp',
          });
          return (
            <div
              key={i}
              style={{
                fontFamily: 'Georgia, serif',
                fontSize: 84,
                fontWeight: 600,
                color: COLORS[block.color],
                textAlign: 'center',
                lineHeight: 1.25,
                opacity: t,
                transform: `translateX(${(1 - t) * -30}px)`,
              }}
            >
              {block.text}
            </div>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};

export const LessonVideo: React.FC<LessonProps> = (props) => {
  const {fps} = useVideoConfig();
  return (
    <AbsoluteFill style={{backgroundColor: props.backgroundColor}}>
      {props.scenes.map((scene, i) => {
        const from = Math.round(scene.start * fps);
        const durationInFrames = Math.max(1, Math.round((scene.end - scene.start) * fps));
        return (
          <Sequence key={i} from={from} durationInFrames={durationInFrames}>
            <SceneView scene={scene} accent={props.accentColor} />
          </Sequence>
        );
      })}
      <Sequence from={Math.round(props.audio.offsetSec * fps)}>
        <Audio
          src={staticFile(props.audio.file)}
          volume={props.audio.volume}
          playbackRate={props.audio.playbackRate}
        />
      </Sequence>
    </AbsoluteFill>
  );
};
