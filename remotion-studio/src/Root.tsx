import React from 'react';
import {Composition} from 'remotion';
import {FPS, HEIGHT, LessonVideo, LessonProps, WIDTH, durationFor, lessonSchema} from './LessonVideo';
import lesson from '../props/lesson.json';

export const RemotionRoot: React.FC = () => {
  const initial = lesson as LessonProps;
  return (
    <Composition
      id="LessonVideo"
      component={LessonVideo}
      schema={lessonSchema}
      defaultProps={initial}
      fps={FPS}
      width={WIDTH}
      height={HEIGHT}
      durationInFrames={durationFor(initial)}
      calculateMetadata={async ({props}: {props: LessonProps}) => ({durationInFrames: durationFor(props)})}
    />
  );
};
