import React, {useEffect, useState} from 'react';
import {
  AbsoluteFill,
  Audio,
  Sequence,
  continueRender,
  delayRender,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {z} from 'zod';

export const FPS = 30;
export const WIDTH = 1080;
export const HEIGHT = 1920;

export const COLOR_NAMES = ['white', 'yellow', 'blue', 'cyan', 'green', 'red'] as const;
// doskada.py COLORS bilan bir xil bo'r ranglari
const COLORS: Record<(typeof COLOR_NAMES)[number], string> = {
  white: '#eef0e8',
  yellow: '#fadc5c',
  blue: '#8cccfa',
  cyan: '#78e6f0',
  green: '#78f582',
  red: '#ff695f',
};

const FONT = 'CaveatChalk';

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

// Bo'r qirrasi: matn notekis, qo'lda yozilgandek chiqadi (doskada.py chalkify bilan o'xshash)
const ChalkFilter: React.FC = () => (
  <svg width={0} height={0} style={{position: 'absolute'}}>
    <filter id="chalk">
      <feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves={2} seed={3} result="noise" />
      <feDisplacementMap in="SourceGraphic" in2="noise" scale={2.4} xChannelSelector="R" yChannelSelector="G" />
    </filter>
  </svg>
);

// Chapdan o'ngga ochilish (bo'r yozuvi kabi): 0..1 oralig'ida
const reveal = (frame: number, startFrame: number, durFrames: number) =>
  interpolate(frame - startFrame, [0, durFrames], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

const clipFor = (t: number) => `inset(0 ${(1 - t) * 100}% 0 0)`;

const SceneView: React.FC<{
  scene: LessonProps['scenes'][number];
  accent: string;
}> = ({scene, accent}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const titleT = reveal(frame, 0, Math.round(0.6 * fps));

  return (
    <AbsoluteFill style={{padding: 70, paddingTop: 260}}>
      <div style={{filter: 'url(#chalk)', fontFamily: FONT, textAlign: 'center'}}>
        <div
          style={{
            display: 'inline-block',
            fontSize: 118,
            fontWeight: 700,
            lineHeight: 1.1,
            color: COLORS.white,
            clipPath: clipFor(titleT),
          }}
        >
          {scene.title}
        </div>
        <div
          style={{
            height: 9,
            margin: '10px auto 0',
            borderRadius: 5,
            background: accent,
            transform: `scaleX(${titleT})`,
            transformOrigin: 'left',
          }}
        />
        <div style={{marginTop: 110, display: 'flex', flexDirection: 'column', gap: 50}}>
          {scene.blocks.map((block, i) => {
            const delay = Math.round((0.6 + i * 0.7) * fps);
            const t = reveal(frame, delay, Math.round(0.8 * fps));
            return (
              <div
                key={i}
                style={{
                  fontSize: 100,
                  fontWeight: 700,
                  lineHeight: 1.2,
                  color: COLORS[block.color],
                  clipPath: clipFor(t),
                }}
              >
                {block.text}
              </div>
            );
          })}
        </div>
      </div>
    </AbsoluteFill>
  );
};

export const LessonVideo: React.FC<LessonProps> = (props) => {
  const {fps} = useVideoConfig();
  const [handle] = useState(() => delayRender('Caveat shrifti yuklanmoqda'));

  useEffect(() => {
    Promise.all([
      document.fonts.load(`700 100px ${FONT}`),
      document.fonts.load(`400 100px ${FONT}`),
    ])
      .then(() => continueRender(handle))
      .catch(() => continueRender(handle));
  }, [handle]);

  return (
    <AbsoluteFill style={{backgroundColor: props.backgroundColor}}>
      <style>{`
        @font-face { font-family: '${FONT}'; font-weight: 400; src: url('${staticFile('fonts/Caveat-Regular.ttf')}') format('truetype'); }
        @font-face { font-family: '${FONT}'; font-weight: 700; src: url('${staticFile('fonts/Caveat-Bold.ttf')}') format('truetype'); }
      `}</style>
      <ChalkFilter />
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
