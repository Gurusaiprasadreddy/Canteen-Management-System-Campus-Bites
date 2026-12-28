import { io } from 'socket.io-client';
import { BACKEND_URL } from './config';

let socket = null;

export const initializeSocket = () => {
  if (!socket) {
    socket = io(BACKEND_URL, {
      // Read on every (re)connect, so the server knows who is asking
      auth: (cb) => cb({ token: localStorage.getItem('token') }),
      transports: ['websocket', 'polling'],
      reconnection: true,
      reconnectionDelay: 1000
    });

    socket.on('connect', () => {
      console.log('✅ WebSocket connected');
    });

    socket.on('disconnect', () => {
      console.log('❌ WebSocket disconnected');
    });

    socket.on('connect_error', (error) => {
      console.error('WebSocket connection error:', error);
    });
  }

  return socket;
};

export const getSocket = () => {
  if (!socket) {
    return initializeSocket();
  }
  return socket;
};

export const joinRoom = (room) => {
  const socket = getSocket();
  socket.emit('join_room', { room });
  console.log(`Joined room: ${room}`);
};

export const leaveRoom = (room) => {
  const socket = getSocket();
  socket.emit('leave_room', { room });
  console.log(`Left room: ${room}`);
};

export const disconnectSocket = () => {
  if (socket) {
    socket.disconnect();
    socket = null;
  }
};
