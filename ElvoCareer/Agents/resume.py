from langchain_huggingface.embeddings import HuggingFaceEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import Chroma
from dotenv import load_dotenv
from langchain_community.document_loaders import PyMuPDFLoader

load_dotenv()
embed = HuggingFaceEmbeddings(model_name = "")

doc = input("Enter the file name: ")
docs = PyMuPDFLoader.load(doc)
splitter = RecursiveCharacterTextSplitter(
    chunk_size = 20,
    chunk_overlap = 5
)
chunks = splitter.split_documents(docs)
DB = Chroma.from_documents(
    embedding=embed,
    documents=chunks,
    persist_directory="ResumeDB"
)