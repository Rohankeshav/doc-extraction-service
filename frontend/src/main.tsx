import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import './index.css'
import { DocumentListPage } from './pages/DocumentListPage'
import { ReviewRoute } from './pages/ReviewPage'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<DocumentListPage />} />
        <Route path="/documents/:id" element={<ReviewRoute />} />
      </Routes>
    </BrowserRouter>
  </StrictMode>,
)
