import { createRoot } from 'react-dom/client'
import App from './App'
import GuestPage from './guest'
import './style.css'
// 배색 비교용: ?theme=forest|teal|navy (정해지면 지운다)
const theme = new URLSearchParams(location.search).get('theme')
if (theme) document.documentElement.dataset.theme = theme
// /guest 는 참가자용(QR) 페이지, 나머지(/, /demo)는 관제 화면
createRoot(document.getElementById('root')!).render(location.pathname === '/guest' ? <GuestPage /> : <App />)
