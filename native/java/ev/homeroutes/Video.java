package ev.homeroutes;

import android.content.Context;
import android.graphics.SurfaceTexture;
import android.opengl.EGL14;
import android.opengl.EGLConfig;
import android.opengl.EGLContext;
import android.opengl.EGLDisplay;
import android.opengl.EGLSurface;
import android.opengl.GLES11Ext;
import android.opengl.GLES20;
import android.os.Handler;
import android.os.HandlerThread;
import android.view.Surface;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.FloatBuffer;

/** Independent software AVC decoder; never opens the OEM Direct.Player decoder. */
final class Video {
    private final HandlerThread thread = new HandlerThread("HomeRoutes-video");
    private final Handler gl;
    private final Context appContext;
    private Capture capture;
    private long captureSession;
    private EGLDisplay display;
    private EGLContext context;
    private EGLConfig config;
    private EGLSurface pbuffer, window;
    private Surface target, decoderSurface;
    private SurfaceTexture frames;
    private long decoder;
    private ByteBuffer annexB, configuration;
    private final FloatBuffer vertices = ByteBuffer.allocateDirect(16 * 4).order(ByteOrder.nativeOrder()).asFloatBuffer();
    private final float[] transform = new float[16];
    private final int[] fitBounds = new int[4];
    private int program, texture, width, height, targetWidth, targetHeight, p, uv, matrix, image;
    private boolean frameReady, calibratedFrame, initialized, contextLost, recoveryPending, retryWindow;
    private final Object gate = new Object();
    private ByteBuffer packet, header;
    private int nalBytes, packetWidth, packetHeight, result;
    private long decoderSession, packetSession, failedSession;
    private boolean reconfigure, pending, expired;
    private String renderStage, failureStage;
    private int timestampFlags, reportedTimestampFlags = -1;
    private long lastTimestamp;

    Video(Context appContext) {
        this.appContext=appContext;
        vertices.put(new float[]{-1,-1,0,0, 1,-1,1,0, -1,1,0,1, 1,1,1,1}).position(0);
        thread.start(); gl = new Handler(thread.getLooper());
        gl.post(new Runnable() { public void run() {
            String stage="Software decoder allocation";
            try {
                long probe=decoderCreate(null,832,720);
                if (probe == 0) throw new IllegalStateException("Independent software AVC decoder unavailable");
                stage="Software decoder release";
                decoderDestroy(probe);
                stage="GL initialization";
                initialize(); initialized = true;
                renderStatus("waiting-frame");
                Bridge.rendererReady();
            } catch (RuntimeException | LinkageError e) {
                initialized=false;
                Bridge.startupFailure(stage,e);
                releaseGraphics();
            }
        }});
    }

    private int shader(int kind, String text) {
        int shader = GLES20.glCreateShader(kind);
        GLES20.glShaderSource(shader, text); GLES20.glCompileShader(shader);
        int[] status = new int[1]; GLES20.glGetShaderiv(shader, GLES20.GL_COMPILE_STATUS, status, 0);
        if (status[0] == 0) { GLES20.glDeleteShader(shader); throw new IllegalStateException("Shader compile failed"); }
        return shader;
    }

    private void initialize() {
        contextLost=false;
        if (display == null) {
            EGLDisplay acquired=EGL14.eglGetDisplay(EGL14.EGL_DEFAULT_DISPLAY);
            int[] version = new int[2];
            if (!EGL14.eglInitialize(acquired, version, 0, version, 1))
                throw new IllegalStateException("EGL initialize failed");
            // Keep one display initialization for this process-lifetime renderer, including context rebuilds.
            display=acquired;
        }
        EGLConfig[] choices = new EGLConfig[1]; int[] count = new int[1];
        int[] attributes = {EGL14.EGL_RENDERABLE_TYPE, EGL14.EGL_OPENGL_ES2_BIT,
            EGL14.EGL_SURFACE_TYPE, EGL14.EGL_WINDOW_BIT | EGL14.EGL_PBUFFER_BIT,
            EGL14.EGL_RED_SIZE,8,EGL14.EGL_GREEN_SIZE,8,EGL14.EGL_BLUE_SIZE,8,EGL14.EGL_ALPHA_SIZE,8,EGL14.EGL_NONE};
        if (!EGL14.eglChooseConfig(display, attributes, 0, choices, 0, 1, count, 0) || count[0] == 0)
            throw new IllegalStateException("No EGL config");
        config = choices[0];
        context = EGL14.eglCreateContext(display, config, EGL14.EGL_NO_CONTEXT,
            new int[]{EGL14.EGL_CONTEXT_CLIENT_VERSION,2,EGL14.EGL_NONE},0);
        if (context == EGL14.EGL_NO_CONTEXT) throw eglFailure("EGL context creation");
        pbuffer = EGL14.eglCreatePbufferSurface(display, config,new int[]{EGL14.EGL_WIDTH,1,EGL14.EGL_HEIGHT,1,EGL14.EGL_NONE},0);
        if (pbuffer == EGL14.EGL_NO_SURFACE) throw eglFailure("EGL pbuffer creation");
        current(pbuffer);
        int vertex=0, fragment=0;
        try {
            vertex = shader(GLES20.GL_VERTEX_SHADER,
                "attribute vec2 p; attribute vec2 uv; uniform mat4 m; varying vec2 t; void main(){gl_Position=vec4(p,0.,1.); t=(m*vec4(uv,0.,1.)).xy;}");
            fragment = shader(GLES20.GL_FRAGMENT_SHADER,
                "#extension GL_OES_EGL_image_external : require\nprecision mediump float; uniform samplerExternalOES image; varying vec2 t; void main(){gl_FragColor=texture2D(image,t);}");
            program = GLES20.glCreateProgram(); GLES20.glAttachShader(program,vertex); GLES20.glAttachShader(program,fragment);
            GLES20.glLinkProgram(program);
        } finally {
            if (vertex != 0) GLES20.glDeleteShader(vertex);
            if (fragment != 0) GLES20.glDeleteShader(fragment);
        }
        int[] status = new int[1]; GLES20.glGetProgramiv(program,GLES20.GL_LINK_STATUS,status,0);
        if (status[0] == 0) throw new IllegalStateException("Shader link failed");
        p=GLES20.glGetAttribLocation(program,"p"); uv=GLES20.glGetAttribLocation(program,"uv");
        matrix=GLES20.glGetUniformLocation(program,"m"); image=GLES20.glGetUniformLocation(program,"image");
    }

    private void releaseGraphics() {
        initialized=false;
        if (display != null && display != EGL14.EGL_NO_DISPLAY) {
            try {
                if (!contextLost && program != 0 && context != null && pbuffer != null
                        && EGL14.eglMakeCurrent(display,pbuffer,pbuffer,context))
                    GLES20.glDeleteProgram(program);
                EGL14.eglMakeCurrent(display,EGL14.EGL_NO_SURFACE,EGL14.EGL_NO_SURFACE,EGL14.EGL_NO_CONTEXT);
                if (window != null && window != EGL14.EGL_NO_SURFACE) EGL14.eglDestroySurface(display,window);
                if (pbuffer != null && pbuffer != EGL14.EGL_NO_SURFACE) EGL14.eglDestroySurface(display,pbuffer);
                if (context != null && context != EGL14.EGL_NO_CONTEXT) EGL14.eglDestroyContext(display,context);
                EGL14.eglReleaseThread();
            } catch (RuntimeException | LinkageError e) { Bridge.failure("GL release",e); }
        }
        context=null; config=null; pbuffer=null; window=null; program=0;
    }

    private void sessionFailure(long session, Throwable error) {
        failedSession=session;
        finishCapture();
        Bridge.startupFailure(failureStage,error);
        stopDecoder();
        if (contextLost || recoveryPending) {
            recoveryPending=true;
            releaseGraphics();
        }
        renderStatus("failed");
    }

    private void renderStatus(String stage) {
        if (stage.equals(renderStage) && timestampFlags == reportedTimestampFlags) return;
        renderStage=stage; reportedTimestampFlags=timestampFlags;
        String value=stage;
        if (timestampFlags != 0) {
            value+=";ts=";
            if ((timestampFlags & 1) != 0) value+="zero,";
            if ((timestampFlags & 2) != 0) value+="nonzero,";
            if ((timestampFlags & 4) != 0) value+="same,";
            if ((timestampFlags & 8) != 0) value+="changed,";
            value=value.substring(0,value.length()-1);
        }
        Bridge.status("sys.ehr.render",value);
    }

    private void checkGl(String where) {
        int error=GLES20.glGetError();
        if (error != GLES20.GL_NO_ERROR) {
            if (error == 0x0507) contextLost=true; // GL_CONTEXT_LOST_KHR is absent from API19's GLES20 constants.
            failureStage=where+" 0x"+Integer.toHexString(error);
            throw new IllegalStateException(failureStage);
        }
    }

    private IllegalStateException eglFailure(String where) {
        int error=EGL14.eglGetError();
        if (error == EGL14.EGL_CONTEXT_LOST) contextLost=true;
        failureStage=where+" 0x"+Integer.toHexString(error);
        return new IllegalStateException(failureStage);
    }

    private void current(EGLSurface surface) {
        if (!EGL14.eglMakeCurrent(display,surface,surface,context)) throw eglFailure("EGL pbuffer context");
    }

    private void windowFailure(String where) {
        int error=EGL14.eglGetError();
        if (error == EGL14.EGL_CONTEXT_LOST) contextLost=true;
        failureStage=where+" 0x"+Integer.toHexString(error);
        IllegalStateException failure=new IllegalStateException(failureStage);
        retryWindow=window == null && error == EGL14.EGL_BAD_ALLOC;
        if (!retryWindow && error != EGL14.EGL_BAD_SURFACE && error != EGL14.EGL_BAD_NATIVE_WINDOW) throw failure;
        // A vanished Home window must not discard the phone decoder's reference frames.
        Bridge.visible(target,decoderSession,false);
        current(pbuffer);
        if (window != null) { EGL14.eglDestroySurface(display,window); window=null; }
        Bridge.startupFailure(failureStage,failure);
        renderStatus("waiting-target");
        if (retryWindow) Bridge.requestReplacement(target);
    }

    void target(final Surface surface, final int w, final int h) {
        gl.post(new Runnable() { public void run() {
            failureStage="Home surface";
            Surface previous=target;
            target=surface; targetWidth=w; targetHeight=h;
            try {
                if (initialized) current(pbuffer);
                if (window != null) { EGL14.eglDestroySurface(display,window); window = null; }
                if (!initialized || surface == null) return;
                createWindow();
                if (frameReady) draw();
            } catch (RuntimeException | LinkageError e) {
                recoveryPending=true;
                sessionFailure(Bridge.currentSession(),e);
            } finally {
                if (previous != null && previous != surface) previous.release();
            }
        }});
    }

    private void createWindow() {
        retryWindow=false;
        if (target == null) return;
        window=EGL14.eglCreateWindowSurface(display,config,target,new int[]{EGL14.EGL_NONE},0);
        if (window == EGL14.EGL_NO_SURFACE) {
            window=null; windowFailure("Home surface");
        }
    }

    synchronized int frame(ByteBuffer h, ByteBuffer p, int n, int w, int he, boolean first, long session) {
        boolean interrupted = false;
        int outcome;
        boolean abandoned;
        synchronized (gate) {
            if (pending) return -1;
            header=h; packet=p; nalBytes=n; packetWidth=w; packetHeight=he;
            reconfigure=first; packetSession=session; pending=true; expired=false;
            if (!gl.post(input)) { pending=false; header=null; packet=null; return -1; }
            long deadline=System.nanoTime()+2_000_000_000L;
            while (pending) {
                long remaining=deadline-System.nanoTime();
                if (remaining <= 0) break;
                try { gate.wait(remaining/1_000_000L,(int)(remaining%1_000_000L)); }
                catch (InterruptedException e) { interrupted=true; break; }
            }
            abandoned=expired=pending;
            header=null; packet=null;
            outcome=abandoned ? -1 : result;
        }
        if (interrupted) Thread.currentThread().interrupt();
        if (abandoned) {
            Bridge.startupFailure("Video frame handoff",new IllegalStateException("Renderer did not finish the frame"));
            Bridge.stopped(session);
        }
        return outcome;
    }

    private final Runnable input = new Runnable() { public void run() {
        int outcome=-1;
        failureStage="AVC decoder session";
        try {
            if (!Bridge.active(packetSession) || failedSession == packetSession) return;
            if (!initialized && !recoveryPending) return;
            if (packetWidth < 1 || packetHeight < 1 || packetWidth > 832 || packetHeight > 720
                    || (packetWidth & 1) != 0 || (packetHeight & 1) != 0)
                throw new IllegalStateException("Invalid decoder dimensions");
            boolean configure=decoder == 0 || decoderSession != packetSession || reconfigure
                || width != packetWidth || height != packetHeight;
            if (capture != null && captureSession != packetSession) finishCapture();
            if (configure && capture == null) {
                capture=Capture.arm(appContext);
                if (capture != null) {
                    captureSession=packetSession;
                    gl.postDelayed(capture,Capture.DURATION_MS);
                }
            }
            // Only bounded CPU work may hold the lease on the native buffers.
            synchronized (gate) {
                if (expired) return;
                if (configure) {
                    byte[][] csd=Avc.configuration(header);
                    if (configuration == null) configuration=ByteBuffer.allocateDirect(65536);
                    configuration.clear(); configuration.put(csd[0]); configuration.put(csd[1]);
                }
                if (annexB == null) annexB=ByteBuffer.allocateDirect(Avc.MAX_FRAME).order(ByteOrder.BIG_ENDIAN);
                annexB.clear();
                Avc.annexB(packet,nalBytes,annexB);
                if (capture != null) capture.stage(header,packet,nalBytes,configure);
                header=null; packet=null;
            }
            if (!Bridge.active(packetSession)) return;
            if (capture != null) capture.finishIfBounded();
            if (configure) {
                stopDecoder();
                if (recoveryPending) {
                    failureStage="GL reconstruction";
                    initialize();
                    initialized=true;
                }
                // A replacement can also fail. Try again on a new stream, never per packet.
                if (recoveryPending || (retryWindow && decoderSession != packetSession)) {
                    recoveryPending=true;
                    createWindow();
                    recoveryPending=false;
                    failureStage="AVC decoder session";
                }
                renderStatus("waiting-frame");
                decoderSession=packetSession;
                width=packetWidth; height=packetHeight;
                current(pbuffer);
                int[] textures = new int[1]; GLES20.glGenTextures(1, textures, 0); texture = textures[0];
                GLES20.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, texture);
                GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES20.GL_TEXTURE_MIN_FILTER, GLES20.GL_LINEAR);
                GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES20.GL_TEXTURE_MAG_FILTER, GLES20.GL_LINEAR);
                GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES20.GL_TEXTURE_WRAP_S, GLES20.GL_CLAMP_TO_EDGE);
                GLES20.glTexParameteri(GLES11Ext.GL_TEXTURE_EXTERNAL_OES, GLES20.GL_TEXTURE_WRAP_T, GLES20.GL_CLAMP_TO_EDGE);
                frames = new SurfaceTexture(texture);
                decoderSurface = new Surface(frames);
                decoder=decoderCreate(decoderSurface,width,height);
                if (decoder == 0) throw new IllegalStateException("Independent software AVC decoder unavailable");
                decode(configuration);
            }
            if (!Bridge.active(packetSession)) return;
            decode(annexB);
            outcome=Bridge.active(packetSession) ? 0 : -1;
        } catch (RuntimeException | LinkageError e) {
            sessionFailure(packetSession,e);
        } finally {
            synchronized (gate) {
                result=outcome;
                pending=false;
                gate.notifyAll();
            }
        }
    }};

    private final Runnable endCalibration = new Runnable() { public void run() {
        decoderEndCalibration(decoder);
        calibratedFrame=false;
        frameReady=false;
        Bridge.visible(target,decoderSession,false);
        renderStatus("waiting-frame");
    }};

    private void decode(ByteBuffer bytes) {
        int decoded=decoderDecode(decoder,bytes,bytes.position());
        if (decoded < 0) throw new IllegalStateException("Software AVC decode failed");
        if (decoded > 0) {
            if (decoded == 2 && !calibratedFrame) {
                calibratedFrame=true;
                gl.postDelayed(endCalibration,4000);
            } else if (decoded == 1 && calibratedFrame) {
                calibratedFrame=false;
                gl.removeCallbacks(endCalibration);
            }
            if (!frameReady) renderStatus("frame-posted");
            presentFrame();
        }
    }

    private void presentFrame() {
        if (!Bridge.active(decoderSession)) return;
        try {
            // Consume each posted buffer before decoding again on this same GL thread.
            failureStage="GL texture latch";
            current(pbuffer); frames.updateTexImage(); frames.getTransformMatrix(transform);
            checkGl("GL texture latch");
            long timestamp=frames.getTimestamp();
            timestampFlags |= timestamp == 0 ? 1 : 2;
            if (frameReady) timestampFlags |= timestamp == lastTimestamp ? 4 : 8;
            lastTimestamp=timestamp;
            if (!frameReady) renderStatus("texture-latched");
            frameReady=true; draw();
        } catch (RuntimeException | LinkageError e) {
            recoveryPending=true;
            throw e;
        }
    }

    private void draw() {
        if (!frameReady || !Bridge.active(decoderSession)) return;
        if (window == null || !Bridge.presentable(target,decoderSession)) {
            renderStatus("waiting-target");
            return;
        }
        if (!EGL14.eglMakeCurrent(display,window,window,context)) {
            windowFailure("Home context"); return;
        }
        if (CcncAccess.widgetMode()) {
            Viewport.fit(width,height,targetWidth,targetHeight,fitBounds);
            GLES20.glViewport(0,0,targetWidth,targetHeight);
            GLES20.glClearColor(0f,0f,0f,1f);
            GLES20.glClear(GLES20.GL_COLOR_BUFFER_BIT);
            GLES20.glViewport(fitBounds[0],fitBounds[1],fitBounds[2],fitBounds[3]);
        } else GLES20.glViewport(0,0,targetWidth,targetHeight);
        GLES20.glUseProgram(program);
        vertices.position(0); GLES20.glVertexAttribPointer(p,2,GLES20.GL_FLOAT,false,16,vertices); GLES20.glEnableVertexAttribArray(p);
        vertices.position(2); GLES20.glVertexAttribPointer(uv,2,GLES20.GL_FLOAT,false,16,vertices); GLES20.glEnableVertexAttribArray(uv);
        GLES20.glUniformMatrix4fv(matrix,1,false,transform,0);
        GLES20.glActiveTexture(GLES20.GL_TEXTURE0); GLES20.glBindTexture(GLES11Ext.GL_TEXTURE_EXTERNAL_OES,texture);
        GLES20.glUniform1i(image,0);
        GLES20.glDrawArrays(GLES20.GL_TRIANGLE_STRIP,0,4);
        checkGl("GL draw");
        if (!EGL14.eglSwapBuffers(display,window)) {
            windowFailure("Home frame swap"); return;
        }
        String stage=calibratedFrame ? "calibration" : "swap-ok";
        if (!stage.equals(renderStage)) Bridge.status("sys.ehr.java","");
        renderStatus(stage);
        Bridge.visible(target,decoderSession,true);
    }

    void stop(final long session) { gl.post(new Runnable() { public void run() {
        if (captureSession == session) finishCapture();
        if (decoderSession == session) { stopDecoder(); renderStatus("waiting-frame"); }
    }}); }

    private void finishCapture() {
        if (capture != null) {
            gl.removeCallbacks(capture);
            capture.run();
            capture=null;
        }
    }

    private void stopDecoder() {
        if (calibratedFrame) gl.removeCallbacks(endCalibration);
        calibratedFrame=false;
        frameReady=false; timestampFlags=0; lastTimestamp=0;
        Bridge.visible(target,decoderSession,false);
        if (decoder != 0) {
            try { decoderDestroy(decoder); }
            catch (RuntimeException | LinkageError e) { Bridge.failure("Decoder release",e); }
            finally { decoder=0; }
        }
        if (decoderSurface != null) { decoderSurface.release(); decoderSurface=null; }
        if (frames != null) { frames.release(); frames=null; }
        if (texture != 0) {
            if (!contextLost) {
                if (EGL14.eglMakeCurrent(display,pbuffer,pbuffer,context))
                    GLES20.glDeleteTextures(1,new int[]{texture},0);
                else {
                    Bridge.startupFailure("GL texture release",eglFailure("EGL pbuffer context"));
                    recoveryPending=true;
                    releaseGraphics();
                }
            }
            texture=0;
        }
    }

    private static native long decoderCreate(Surface surface, int width, int height);
    private static native int decoderDecode(long handle, ByteBuffer data, int size);
    private static native void decoderEndCalibration(long handle);
    private static native void decoderDestroy(long handle);
}
